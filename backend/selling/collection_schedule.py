"""Masters › Mail › Collection Schedule (Sidharth, 2026-12-19, preview
collection-agent/3): the steps and switches of the Collection Agent's mails
(selling/collection_agent.py), and "If Switched On Today": what it would send
for a company today, so it can be checked before it is switched on."""

from __future__ import annotations

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from core.api import EDIT, VIEW, Signed, _check
from core.companies import visible_companies
from core.models import MailTemplate
from selling import collection_agent
from selling.models import CollectionSchedule, CollectionStep
from tenancy.context import tenant_atomic

CALL_FLAGS = (
    "call_broken_promise", "call_after_final", "call_over_limit", "call_slow_payer",
    "call_mail_failed",
)  # fmt: skip
# Suggest Hold and the salesmen's morning list; also left as they are when not sent.
MORE = ("suggest_hold", "hold_after_days", "morning_list", "morning_hour")


def _template(pk) -> MailTemplate | None:
    if pk in (None, ""):
        return None
    t = MailTemplate.objects.filter(pk=pk, used_for=MailTemplate.PAYMENT_REMINDER).first()
    if t is None:
        raise ValidationError({"template": ["Pick a payment reminder mail template."]})
    return t


def _out(s: CollectionSchedule) -> dict:
    steps = list(s.steps.select_related("template"))
    return {
        "id": s.pk,
        "is_on": s.is_on,
        "send_hour": s.send_hour,
        "skip_sundays": s.skip_sundays,
        "copy_salesman": s.copy_salesman,
        "min_due": str(s.min_due),
        "repeat_days": s.repeat_days,
        "repeat_max": s.repeat_max,
        "repeat_template": s.repeat_template_id,
        "steps": [
            {"days": st.days, "before": st.before, "template": st.template_id} for st in steps
        ],
        "templates": [
            {"id": t.id, "name": t.name, "is_default": t.is_default, "is_active": t.is_active}
            for t in MailTemplate.objects.filter(used_for=MailTemplate.PAYMENT_REMINDER).order_by(
                "-is_default", "name"
            )
        ],
        "example": collection_agent.example(s, steps),
        "last_run_on": s.last_run_on.strftime("%d-%m-%Y") if s.last_run_on else "",
        **{f: getattr(s, f) for f in CALL_FLAGS},
        "call_after_final_days": s.call_after_final_days,
        "slow_payer_above": str(s.slow_payer_above),
        **{f: getattr(s, f) for f in MORE},
        "last_morning_on": s.last_morning_on,
    }


class _Step(serializers.Serializer):
    days = serializers.IntegerField(min_value=0, max_value=365)
    before = serializers.BooleanField()
    template = serializers.IntegerField(allow_null=True, required=False)


class _Schedule(serializers.Serializer):
    is_on = serializers.BooleanField()
    send_hour = serializers.IntegerField(min_value=0, max_value=23)
    skip_sundays = serializers.BooleanField()
    copy_salesman = serializers.BooleanField()
    min_due = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"))
    repeat_days = serializers.IntegerField(min_value=0, max_value=365)
    repeat_max = serializers.IntegerField(min_value=0, max_value=52)
    repeat_template = serializers.IntegerField(allow_null=True, required=False)
    steps = _Step(many=True)
    # "Call Today When" (Collections screen); left as they are when not sent.
    call_broken_promise = serializers.BooleanField(required=False)
    call_after_final = serializers.BooleanField(required=False)
    call_after_final_days = serializers.IntegerField(min_value=0, max_value=365, required=False)
    call_over_limit = serializers.BooleanField(required=False)
    call_slow_payer = serializers.BooleanField(required=False)
    slow_payer_above = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False
    )
    call_mail_failed = serializers.BooleanField(required=False)
    suggest_hold = serializers.BooleanField(required=False)
    hold_after_days = serializers.IntegerField(min_value=1, max_value=365, required=False)
    morning_list = serializers.BooleanField(required=False)
    morning_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)


class ScheduleView(APIView):
    """GET: the group's collection schedule. PUT: change it (masters.edit);
    only the Owner may switch the mails on or off."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        return Response(_out(collection_agent.current()))

    @tenant_atomic()
    def put(self, request):
        _check(request, EDIT)
        ser = _Schedule(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if not d["steps"]:
            raise ValidationError({"steps": ["Give at least one step."]})
        s = CollectionSchedule.objects.select_for_update().get(pk=collection_agent.current().pk)
        if d["is_on"] != s.is_on and not request.user.is_owner:
            raise PermissionDenied("Only the Owner may switch the collection mails on or off.")
        for f in ("is_on", "send_hour", "skip_sundays", "copy_salesman", "min_due",
                  "repeat_days", "repeat_max"):  # fmt: skip
            setattr(s, f, d[f])
        for f in (*CALL_FLAGS, "call_after_final_days", "slow_payer_above", *MORE):
            if f in d:
                setattr(s, f, d[f])
        s.repeat_template = _template(d.get("repeat_template"))
        s.save()
        s.steps.all().delete()
        for n, st in enumerate(d["steps"], 1):
            CollectionStep.objects.create(
                schedule=s, position=n, days=st["days"], before=st["before"],
                template=_template(st.get("template")),
            )  # fmt: skip
        recorder.touch(s)
        return Response(_out(s))


class PreviewView(APIView):
    """GET companies/<id>/collection-schedule/preview/: the mails the agent
    would send for this company today (nothing is sent)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        if not request.user.can("sales.view"):
            raise PermissionDenied("Your role does not allow this.")
        company = visible_companies(request.user).filter(pk=pk).first()
        if company is None:
            raise ValidationError({"company": ["No such company."]})
        today = timezone.localdate()
        rows = collection_agent.preview(company, today)
        return Response({"as_on": today.strftime("%d-%m-%Y"), "rows": rows})
