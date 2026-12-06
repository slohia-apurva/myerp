"""Report Schedules: any report mailed on a schedule (Sidharth, 2026-12-05/06,
previews mockups/report-schedules/1-3, approved "make sure it allows multiple
schedules, e.g. one customer daily and another weekly").

"Schedule Email…" in a report's Actions menu saves the report's filters with a
name, a Period that moves with each mail (as on the day sent, last week, last
month, …), How Often (daily, weekly, monthly, quarterly, yearly at an hour),
Send To (users, roles, the customer's contacts, typed addresses), Send From (a
company's mailbox) and PDF / Excel / Both. Admin › Report Schedules lists them
with the mails sent. The hourly scheduler (run_scheduled) calls `run_due`.

Each mail is made with the rights of the person who made the schedule, checked
again every time (core/report_kinds.py), so it never shows more than they can
see. A mail that cannot be made or sent rings that person's bell.
"""

from __future__ import annotations

import calendar
import datetime
import logging

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import mail, notifications, print_mark, printout, report_kinds
from core.api import Signed
from core.models import Company, MailAccount, Party, PartyContact, ReportMail, ReportSchedule
from tenancy.context import tenant_atomic

log = logging.getLogger(__name__)

# Period: the dates each mail is for, counted from the day it is sent.
AS_ON_PERIODS = [
    ("today", "As on the day it is sent"),
    ("yesterday", "As on the day before"),
    ("month_end", "As on the last day of last month"),
    ("fixed", "As on a fixed date"),
]
RANGE_PERIODS = [
    ("yesterday", "Yesterday"),
    ("last_week", "Last Week (Monday to Sunday)"),
    ("month_to_date", "Month to Date"),
    ("last_month", "Last Month"),
    ("last_quarter", "Last Quarter"),
    ("year_to_date", "Year to Date (from 1 April)"),
    ("fixed", "Fixed From / To"),
]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MONTHS = list(calendar.month_name)[1:]
KEEP_MAILS = 50


def periods(report: report_kinds.Report) -> list[tuple[str, str]]:
    return RANGE_PERIODS if report.ranged else AS_ON_PERIODS


def dates(
    s: ReportSchedule, report: report_kinds.Report, day: datetime.date
) -> tuple[datetime.date | None, datetime.date]:
    """(from, to) of the mail sent on `day`; from is None for an "as on" report."""
    p = s.period
    if not report.ranged:
        if p == "today":
            return None, day
        if p == "yesterday":
            return None, day - datetime.timedelta(days=1)
        if p == "month_end":
            return None, day.replace(day=1) - datetime.timedelta(days=1)
        return None, s.fixed_to or day
    if p == "yesterday":
        y = day - datetime.timedelta(days=1)
        return y, y
    if p == "last_week":
        monday = day - datetime.timedelta(days=day.weekday() + 7)
        return monday, monday + datetime.timedelta(days=6)
    if p == "month_to_date":
        return day.replace(day=1), day
    if p == "last_month":
        end = day.replace(day=1) - datetime.timedelta(days=1)
        return end.replace(day=1), end
    if p == "last_quarter":
        first = datetime.date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
        end = first - datetime.timedelta(days=1)
        return datetime.date(end.year, end.month - 2, 1), end
    if p == "year_to_date":
        year = day.year if day.month >= 4 else day.year - 1
        return datetime.date(year, 4, 1), day
    return s.fixed_from or day, s.fixed_to or day


def period_text(start: datetime.date | None, end: datetime.date) -> str:
    if start is None:
        return f"As on {report_kinds.dmy(end)}"
    if start == end:
        return report_kinds.dmy(end)
    return f"{report_kinds.dmy(start)} to {report_kinds.dmy(end)}"


# How often ----------------------------------------------------------------------------


def _runs_on(s: ReportSchedule, day: datetime.date) -> bool:
    if s.frequency == ReportSchedule.DAILY:
        return True
    if s.frequency == ReportSchedule.WEEKLY:
        return day.weekday() == s.weekday
    if s.frequency == ReportSchedule.QUARTERLY and day.month % 3 != 1:
        return False
    if s.frequency == ReportSchedule.YEARLY and day.month != s.month:
        return False
    last = calendar.monthrange(day.year, day.month)[1]
    return day.day == (last if s.month_day == 0 else min(s.month_day, last))


def next_due(s: ReportSchedule, after: datetime.datetime) -> datetime.datetime | None:
    """The first sending time after `after`, at the schedule's hour, Indian time."""
    tz = timezone.get_current_timezone()
    local = timezone.localtime(after, tz)
    day = local.date()
    for _ in range(400):
        if _runs_on(s, day):
            at = timezone.make_aware(datetime.datetime.combine(day, datetime.time(s.hour)), tz)
            if at > after:
                return at
        day += datetime.timedelta(days=1)
    return None


def how_often(s: ReportSchedule) -> str:
    hour = datetime.time(s.hour).strftime("%-I:%M %p")
    day = "last day" if s.month_day == 0 else _ordinal(s.month_day)
    if s.frequency == ReportSchedule.DAILY:
        return f"Daily, {hour}"
    if s.frequency == ReportSchedule.WEEKLY:
        return f"Weekly, {WEEKDAYS[s.weekday]} {hour}"
    if s.frequency == ReportSchedule.MONTHLY:
        return f"Monthly, {day} {hour}"
    if s.frequency == ReportSchedule.QUARTERLY:
        return f"Quarterly, {day} of Jan/Apr/Jul/Oct {hour}"
    return f"Yearly, {day} {MONTHS[s.month - 1]} {hour}"


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# Who gets it ---------------------------------------------------------------------------


def addresses(s: ReportSchedule) -> list[str]:
    """Every address the mail goes to now: users and roles as they are today."""
    from accounts.models import User

    out: list[str] = []
    for r in s.send_to:
        kind, pk = r.get("kind"), r.get("id")
        if kind == "user":
            out += User.objects.filter(pk=pk, is_active=True).values_list("email", flat=True)
        elif kind == "role":
            out += User.objects.filter(
                roles__pk=pk, roles__is_active=True, is_active=True
            ).values_list("email", flat=True)
        elif kind == "contact":
            out += (
                PartyContact.objects.filter(pk=pk).exclude(email="").values_list("email", flat=True)
            )
        elif kind == "email" and r.get("email"):
            out.append(r["email"])
    seen: dict[str, None] = {}
    for a in out:
        if a and a.strip().lower() not in seen:
            seen[a.strip().lower()] = None
    return list(seen)


def choices(user, report: report_kinds.Report, params: dict) -> dict:
    """What the Send To and Send From pickers offer."""
    from accounts.models import Role, User

    contacts = []
    raw = str(params.get(report.party) or "") if report.party else ""
    if raw.isdigit():
        party = Party.objects.filter(pk=int(raw)).first()
        if party:
            contacts = [
                {
                    "kind": "contact",
                    "id": c.pk,
                    "email": c.email,
                    "label": f"{c.name} · {c.email} (customer contact)",
                }
                for c in party.contacts.exclude(email="").order_by("-is_primary", "name")
            ]
    users = [
        {"kind": "user", "id": u.pk, "email": u.email, "label": f"{u.display_name} (user)"}
        for u in User.objects.filter(is_active=True).order_by("full_name", "email")
    ]
    roles = [
        {"kind": "role", "id": r.pk, "email": "", "label": f"{r.name} (users with this role)"}
        for r in Role.objects.filter(is_active=True).order_by("name")
    ]
    senders = [
        {"id": a.company_id, "name": f"{a.company.name} mail account"}
        for a in MailAccount.objects.select_related("company").order_by("company__name")
        if a.password
    ]
    return {"recipients": contacts + users + roles, "senders": senders}


# Making and sending one mail -------------------------------------------------------------


def make(s: ReportSchedule, day: datetime.date):
    """(report, built, start, end) for the mail sent on `day`, as the maker."""
    report = report_kinds.get(s.report)
    why = report_kinds.refusal(report, s.made_by, s.company)
    if why:
        raise report_kinds.Refused(why)
    start, end = dates(s, report, day)
    params = {**s.params}
    if report.ranged:
        params[report.dates[0]], params[report.dates[1]] = start.isoformat(), end.isoformat()
    else:
        params[report.dates[0]] = end.isoformat()
    run = report_kinds.Run(user=s.made_by, company=s.company, params=params, start=start, end=end)
    try:
        built = report.build(run)
    except (ValidationError, NotFound, PermissionDenied) as exc:
        raise report_kinds.Refused(report_kinds._words(exc.detail)) from exc
    return report, built, start, end


def files(s: ReportSchedule, report, built, end: datetime.date) -> list[tuple[str, bytes, str]]:
    stem = printout._slug(f"{report.title}-{end.isoformat()}")
    sheets = built.sheets or [
        {"title": report.title, "columns": ["Note"], "rows": [["Nothing to show for this period."]]}
    ]
    out = []
    if s.attach in (ReportSchedule.PDF, ReportSchedule.BOTH):
        data = built.pdf or printout.pdf(
            report.title,
            built.scope,
            sheets,
            print_mark.mark(s.company or print_mark.group_company()),
        )
        out.append((f"{stem}.pdf", data, "application/pdf"))
    if s.attach in (ReportSchedule.EXCEL, ReportSchedule.BOTH):
        out.append(
            (
                f"{stem}.xlsx",
                printout.xlsx(report.title, built.scope, sheets),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        )
    return out


def send(s: ReportSchedule, day: datetime.date, to: list[str], *, test: bool = False) -> ReportMail:
    """Make the report and mail it; the ReportMail says what happened (not saved)."""
    period = ""
    try:
        report, built, start, end = make(s, day)
        period = period_text(start, end)
        if not to:
            raise report_kinds.Refused("Nobody to send it to: no address is left in Send To.")
        if built.rows == 0 and s.skip_empty and not test:
            return ReportMail(
                schedule=s,
                at=timezone.now(),
                period=period,
                to=to,
                rows=0,
                status=ReportMail.SKIPPED,
                note="Skipped: the report is empty.",
            )
        place = s.company.name if s.company else _group()
        subject = f"{report.title} – {place} – {period}"
        lines = [
            f"{s.name}",
            f"{report.title}: {built.scope}",
            built.summary or report_kinds.count(built.rows, "line", "lines"),
            "",
            f"Sent automatically by MyERP ({how_often(s)}). Change or stop it in "
            "Admin › Report Schedules.",
        ]
        if test:
            lines.insert(0, "Test mail, sent with Send Now to Me.\n")
        mail.send(
            s.send_from,
            to=to,
            subject=("Test: " if test else "") + subject,
            text="\n".join(lines),
            files=files(s, report, built, end),
        )
    except mail.NotSetUp as exc:
        return _failed(s, period, to, str(exc))
    except report_kinds.Refused as exc:
        return _failed(s, period, to, str(exc))
    except ValidationError as exc:
        return _failed(s, period, to, report_kinds._words(exc.detail))
    return ReportMail(
        schedule=s,
        at=timezone.now(),
        period=period,
        to=to,
        rows=built.rows,
        status=ReportMail.TEST if test else ReportMail.SENT,
    )


def _failed(s, period, to, why: str) -> ReportMail:
    return ReportMail(
        schedule=s,
        at=timezone.now(),
        period=period,
        to=to,
        status=ReportMail.FAILED,
        note=why[:300],
    )


def _group() -> str:
    return printout._group_name() or "Group"


def run_due(now: datetime.datetime) -> tuple[int, int]:
    """Send every schedule that is due: (sent or skipped, failed)."""
    done = failed = 0
    due = ReportSchedule.objects.filter(paused=False, next_due_at__lte=now).select_related(
        "made_by", "company", "send_from"
    )
    for s in due.order_by("next_due_at", "pk"):
        day = timezone.localtime(s.next_due_at).date()
        try:
            got = send(s, day, addresses(s))
        except Exception as exc:  # one bad report must not stop the others
            log.exception("Report schedule %s failed", s.pk)
            got = _failed(s, "", [], f"The report could not be made: {exc}")
        with tenant_atomic():
            got.save()
            s.last_sent_at, s.last_status, s.last_note = got.at, got.status, got.note
            s.next_due_at = next_due(s, now)
            s.save(update_fields=["last_sent_at", "last_status", "last_note", "next_due_at"])
            old = s.mails.values_list("pk", flat=True)[KEEP_MAILS:]
            ReportMail.objects.filter(pk__in=list(old)).delete()
            if got.status == ReportMail.FAILED:
                failed += 1
                notifications.notify(
                    [s.made_by],
                    s.company,
                    f"Scheduled report not sent: {s.name}",
                    got.note,
                    f"#/report-schedules/{s.pk}",
                )
            else:
                done += 1
    return done, failed


# The screens -----------------------------------------------------------------------------


def _mine(request):
    rows = ReportSchedule.objects.select_related("company", "made_by", "send_from")
    return rows if request.user.is_owner else rows.filter(made_by=request.user)


def _one(request, pk: int) -> ReportSchedule:
    s = _mine(request).filter(pk=pk).first()
    if s is None:
        raise NotFound("No such schedule.")
    return s


def _period_label(s: ReportSchedule, report) -> str:
    label = dict(periods(report)).get(s.period, s.period)
    if s.period == "fixed":
        start, end = dates(s, report, timezone.localdate())
        return period_text(start, end)
    return label


def _local(at) -> str | None:
    return timezone.localtime(at).strftime("%d-%m-%Y %H:%M") if at else None


def out(s: ReportSchedule) -> dict:
    report = report_kinds.REPORTS.get(s.report)
    return {
        "id": s.pk,
        "name": s.name,
        "report": s.report,
        "report_title": report.title if report else s.report,
        "page": report.page if report else "",
        "company": s.company_id,
        "company_name": s.company.name if s.company else "Group (all companies)",
        "params": s.params,
        "period": s.period,
        "period_label": _period_label(s, report) if report else s.period,
        "fixed_from": s.fixed_from,
        "fixed_to": s.fixed_to,
        "frequency": s.frequency,
        "weekday": s.weekday,
        "month_day": s.month_day,
        "month": s.month,
        "hour": s.hour,
        "how_often": how_often(s),
        "send_to": s.send_to,
        "send_to_text": ", ".join(r.get("label", "").split(" (")[0] for r in s.send_to),
        "send_from": s.send_from_id,
        "send_from_name": s.send_from.name,
        "attach": s.attach,
        "skip_empty": s.skip_empty,
        "paused": s.paused,
        "made_by": s.made_by.display_name,
        "next_due_at": None if s.paused else _local(s.next_due_at),
        "last_sent_at": _local(s.last_sent_at),
        "last_status": s.last_status,
        "last_note": s.last_note,
    }


class _Recipient(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["user", "role", "contact", "email"])
    id = serializers.IntegerField(required=False, allow_null=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    label = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate(self, data):
        if data["kind"] == "email" and not data.get("email"):
            raise ValidationError({"email": ["Type an email address."]})
        if data["kind"] != "email" and not data.get("id"):
            raise ValidationError({"id": ["Pick from the list."]})
        if data["kind"] == "email":
            data["label"] = data["email"]
        return data


class _Schedule(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    report = serializers.CharField(max_length=60)
    company = serializers.IntegerField(required=False, allow_null=True)
    params = serializers.DictField(required=False)
    period = serializers.CharField(max_length=20)
    fixed_from = serializers.DateField(required=False, allow_null=True)
    fixed_to = serializers.DateField(required=False, allow_null=True)
    frequency = serializers.ChoiceField(choices=[f for f, _ in ReportSchedule.FREQUENCIES])
    weekday = serializers.IntegerField(min_value=0, max_value=6, default=0)
    month_day = serializers.IntegerField(min_value=0, max_value=31, default=1)
    month = serializers.IntegerField(min_value=1, max_value=12, default=4)
    hour = serializers.IntegerField(min_value=0, max_value=23)
    send_to = _Recipient(many=True)
    send_from = serializers.IntegerField()
    attach = serializers.ChoiceField(choices=[a for a, _ in ReportSchedule.ATTACH])
    skip_empty = serializers.BooleanField(default=True)
    paused = serializers.BooleanField(default=False)


# Filters a schedule keeps: plain text and numbers, never the period's own dates.
def _clean_params(report, params: dict) -> dict:
    kept = {}
    for k, v in (params or {}).items():
        if k in report.dates or k in ("page", "all", "download") or v in (None, ""):
            continue
        if not isinstance(v, str | int | bool) or len(str(v)) > 200:
            raise ValidationError({"params": [f"The filter {k} cannot be kept."]})
        kept[str(k)[:40]] = str(v)
    return kept


def _filled(request, data: dict, s: ReportSchedule | None = None) -> ReportSchedule:
    """The schedule from the dialog, checked; not saved."""
    report = report_kinds.get(data["report"])
    company = None
    if report.company:
        company = Company.objects.filter(pk=data.get("company")).first()
        if company is None:
            raise ValidationError({"company": ["Pick a company."]})
    why = report_kinds.refusal(report, request.user, company)
    if why:
        raise PermissionDenied(why)
    period = data["period"]
    if period not in dict(periods(report)):
        raise ValidationError({"period": ["Pick a period from the list."]})
    if period == "fixed":
        if not data.get("fixed_to") or (report.ranged and not data.get("fixed_from")):
            raise ValidationError({"fixed_to": ["Give the dates."]})
        if report.ranged and data["fixed_from"] > data["fixed_to"]:
            raise ValidationError({"fixed_to": ["The To date is before the From date."]})
    if not data["send_to"]:
        raise ValidationError({"send_to": ["Pick at least one person or address."]})
    sender = MailAccount.objects.filter(company_id=data["send_from"]).first()
    if sender is None or not sender.password:
        raise ValidationError(
            {"send_from": ["That company has no mail account. Set one on the company screen."]}
        )
    params = _clean_params(report, data.get("params") or {})
    if report.party and not str(params.get(report.party, "")).isdigit():
        raise ValidationError({"params": ["Pick a customer on the report first."]})
    s = s or ReportSchedule(made_by=request.user)
    s.name = data["name"].strip()
    s.report, s.company, s.params = report.key, company, params
    s.period = period
    s.fixed_from = data.get("fixed_from") if period == "fixed" and report.ranged else None
    s.fixed_to = data.get("fixed_to") if period == "fixed" else None
    for k in (
        "frequency",
        "weekday",
        "month_day",
        "month",
        "hour",
        "attach",
        "skip_empty",
        "paused",
    ):
        setattr(s, k, data[k])
    s.send_to = [dict(r) for r in data["send_to"]]
    s.send_from = sender.company
    return s


def _save(s: ReportSchedule) -> ReportSchedule:
    s.next_due_at = next_due(s, timezone.now())
    s.save()
    return s


class SetupView(APIView):
    """GET report-schedules/setup/?report=&<the report's filters>: periods,
    who it can go to and which mailboxes can send it."""

    permission_classes = [Signed]

    def get(self, request):
        report = report_kinds.get(request.query_params.get("report", ""))
        return Response(
            {
                "report": report.key,
                "title": report.title,
                "ranged": report.ranged,
                "group": not report.company,
                "periods": [{"value": v, "label": label} for v, label in periods(report)],
                **choices(request.user, report, request.query_params),
            }
        )


class ScheduleListView(APIView):
    """GET report-schedules/?paused=1&name=&report=&company=&send_to=&made_by=&page=
    (Owners see all, others their own); POST makes one."""

    permission_classes = [Signed]

    def get(self, request):
        params = request.query_params
        rows = _mine(request)
        if params.get("paused") != "1":
            rows = rows.filter(paused=False)
        for word in params.get("name", "").split():
            rows = rows.filter(name__icontains=word)
        for word in params.get("company", "").split():
            rows = rows.filter(company__name__icontains=word)
        for word in params.get("made_by", "").split():
            rows = rows.filter(
                Q(made_by__full_name__icontains=word) | Q(made_by__email__icontains=word)
            )
        found = [out(s) for s in rows.order_by("name", "pk")]
        for key in ("report", "send_to"):
            for word in params.get(key, "").lower().split():
                found = [
                    r
                    for r in found
                    if word in r[f"{key}_text" if key == "send_to" else "report_title"].lower()
                ]
        size = 25
        last = max(1, -(-len(found) // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                "count": len(found),
                "page": page,
                "pages": last,
                "page_size": size,
                "results": found[(page - 1) * size : page * size],
            }
        )

    def post(self, request):
        data = _Schedule(data=request.data)
        data.is_valid(raise_exception=True)
        with tenant_atomic():
            s = _save(_filled(request, data.validated_data))
        return Response(out(s), status=201)


class ScheduleView(APIView):
    """GET report-schedules/<id>/ with its mails; PUT changes it; DELETE removes it."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        s = _one(request, pk)
        mails = [
            {
                "id": m.pk,
                "at": _local(m.at),
                "period": m.period,
                "to": len(m.to),
                "rows": m.rows,
                "status": m.status,
                "note": m.note,
            }
            for m in s.mails.all()[:KEEP_MAILS]
        ]
        return Response({**out(s), "mails": mails})

    def put(self, request, pk: int):
        s = _one(request, pk)
        if "name" not in request.data:  # Pause / Resume alone
            paused = request.data.get("paused")
            if not isinstance(paused, bool):
                raise ValidationError({"paused": ["Say paused true or false."]})
            s.paused = paused
            with tenant_atomic():
                _save(s)
            return Response(out(s))
        data = _Schedule(data=request.data)
        data.is_valid(raise_exception=True)
        with tenant_atomic():
            s = _save(_filled(request, data.validated_data, s))
        return Response(out(s))

    def delete(self, request, pk: int):
        s = _one(request, pk)
        with tenant_atomic():
            s.delete()
        return Response(status=204)


class TestView(APIView):
    """POST report-schedules/test/ with the dialog's fields, or
    report-schedules/<id>/test/: "Send Now to Me", to the person alone."""

    permission_classes = [Signed]

    def post(self, request, pk: int | None = None):
        if pk is not None:
            s = _one(request, pk)
            s.made_by = request.user  # made with the rights of whoever presses it
        else:
            data = _Schedule(data=request.data)
            data.is_valid(raise_exception=True)
            s = _filled(request, data.validated_data)
        got = send(s, timezone.localdate(), [request.user.email], test=True)
        if got.status == ReportMail.FAILED:
            raise ValidationError({"detail": got.note})
        if pk is not None:
            with tenant_atomic():
                got.save()
        return Response({"sent_to": request.user.email, "period": got.period, "rows": got.rows})
