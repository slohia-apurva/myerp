"""Quality checks at receiving, part 2 (Sidharth, 2026-12-12, approved previews
mockups/quality-receiving/2 and 3).

Receipt Checks  the company's list (Admin > Quality Settings) is copied onto
                each goods receipt and answered by the store keeper while
                unloading; Submit needs every one answered. A failed check does
                not stop the receipt.
Inspection      when the receipt is submitted, every batch of an item ticked
                "Quality check on receipt" gets a draft Quality Inspection
                (series "quality_inspection", QI-), with the checks of the
                item's list (else its item group's) and the supplier's extra
                checks, and the packages to open picked. The batch stays in
                Quarantine, so no pick list, issue or sale takes it. The bell
                tells the Quality role.
Submit          "Pass Whole Batch" releases the batch; "Reject Whole Batch"
                marks it Rejected and tells the Purchase team. A "must pass"
                check that failed stops a pass unless an Owner ticks "Release
                Anyway" with a reason. Nothing is posted: no stock or books move.
Cancel          Owner only; the batch goes back to Quarantine.

Who may do what: the quality rights (quality.view, create, submit); a list's
"Checked By (Role)" narrows who may submit (Owners always may).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _company, _plain
from buying.models import (
    GoodsReceipt,
    GoodsReceiptCheck,
    QualityInspection,
    QualityInspectionCheck,
)
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Batch, Package, QualityCheck, QualityCheckList
from core.notifications import notify, people_with_roles
from core.quality import choice_list, extra_checks_for, packages_to_open
from tenancy.context import tenant_atomic

KIND = "quality_inspection"  # the series, the attachments' record type, connections
QI = QualityInspection
ZERO = Decimal("0")
PASS, FAIL = "pass", "fail"


def may(user, action: str) -> bool:
    return user.is_owner or user.can(f"quality.{action}")


def _check(request, action: str) -> None:
    if not may(request.user, action):
        raise PermissionDenied("Your role may not do this with quality inspections.")


# --- Checks: copying and judging --------------------------------------------


def _copy_fields(c: QualityCheck, position: int) -> dict:
    return {
        "position": position,
        "name": c.name,
        "kind": c.kind,
        "description": c.description,
        "min_value": c.min_value,
        "max_value": c.max_value,
        "unit": c.unit,
        "choices": c.choices,
        "must_pass": c.must_pass,
        "photo": c.photo,
    }


def _num(text) -> Decimal | None:
    if text in (None, ""):
        return None
    try:
        return Decimal(str(text).replace(",", "").strip())
    except InvalidOperation:
        return None


def _judge_one(c, value) -> bool | None:
    """Whether one answer passes: None when not answered (or a document check,
    judged by its files)."""
    if value in (None, ""):
        return None
    if c.kind == QualityCheck.READING:
        n = _num(value)
        if n is None:
            return None
        return (c.min_value is None or n >= c.min_value) and (
            c.max_value is None or n <= c.max_value
        )
    if c.kind == QualityCheck.CHOICE:
        answers = choice_list(c.choices)
        return value == answers[0] if answers else None
    if c.kind == QualityCheck.PASS_FAIL:
        return {PASS: True, FAIL: False}.get(value)
    return None


def _answer_of(c, data: dict) -> None:
    """Take a check's answer from the form and work out whether it passes."""
    c.note = (data.get("note") or "").strip()[:200]
    if getattr(c, "each_package", False):
        readings = {str(k): str(v).strip() for k, v in (data.get("readings") or {}).items()}
        c.readings = {k: v for k, v in readings.items() if v != ""}
        return
    if c.kind == QualityCheck.READING:
        c.reading = _num(data.get("reading"))
        if data.get("reading") not in (None, "") and c.reading is None:
            raise ValidationError({"checks": [f"{c.name}: give the reading as a number."]})
        c.passed = _judge_one(c, c.reading)
    elif c.kind in (QualityCheck.CHOICE, QualityCheck.PASS_FAIL):
        answer = (data.get("answer") or "").strip()
        if c.kind == QualityCheck.CHOICE and answer and answer not in choice_list(c.choices):
            raise ValidationError({"checks": [f"{c.name}: pick one of its answers."]})
        if c.kind == QualityCheck.PASS_FAIL and answer not in ("", PASS, FAIL):
            raise ValidationError({"checks": [f"{c.name}: answer Pass or Fail."]})
        c.answer = answer
        c.passed = _judge_one(c, answer)


def _package_results(c: QualityInspectionCheck, sample: list[int]) -> dict[int, bool | None]:
    return {pk: _judge_one(c, c.readings.get(str(pk))) for pk in sample}


def _settle(c, has_file: bool, sample: list[int] | None = None) -> None:
    """`passed` for checks judged by more than their own answer: a document
    check by its files, a check on each package by every package opened."""
    if c.kind == QualityCheck.DOCUMENT:
        c.passed = True if has_file else None
    elif getattr(c, "each_package", False):
        results = list(_package_results(c, sample or []).values())
        if not results or any(r is None for r in results):
            c.passed = None
        else:
            c.passed = all(results)


def check_out(c) -> dict:
    out = {
        "position": c.position,
        "name": c.name,
        "kind": c.kind,
        "description": c.description,
        "min_value": c.min_value,
        "max_value": c.max_value,
        "unit": c.unit,
        "choices": choice_list(c.choices),
        "must_pass": c.must_pass,
        "photo": c.photo,
        "passed": c.passed,
        "reading": _plain(c.reading) if c.reading is not None else "",
        "answer": c.answer,
        "note": c.note,
    }
    if isinstance(c, QualityInspectionCheck):
        out.update(source=c.source, each_package=c.each_package, readings=c.readings)
    return out


class AnswerSerializer(serializers.Serializer):
    position = serializers.IntegerField()
    reading = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    answer = serializers.CharField(required=False, allow_blank=True, max_length=100)
    note = serializers.CharField(required=False, allow_blank=True, max_length=200)
    readings = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False)


# --- Receipt Checks on a goods receipt ---------------------------------------


def receipt_checks_save(r: GoodsReceipt, answers: list[dict] | None) -> None:
    """A draft receipt takes the company's Receipt Checks once, then keeps its
    own copy; the answers given are stored by position."""
    if r.status != GoodsReceipt.DRAFT:
        return
    checks = list(r.receipt_checks.all())
    if not checks and r.company.receipt_check_list_id:
        source = r.company.receipt_check_list
        for n, c in enumerate(source.checks.all(), 1):
            checks.append(GoodsReceiptCheck.objects.create(receipt=r, **_copy_fields(c, n)))
    by_position = {a["position"]: a for a in answers or []}
    has_file = attachments.files_of("goods_receipt", r.pk).exists()
    for c in checks:
        if c.position in by_position:
            _answer_of(c, by_position[c.position])
        _settle(c, has_file)
        c.save()


def receipt_checks_template(company) -> list[dict]:
    """The company's Receipt Checks as a new receipt will copy them, unanswered."""
    if not company.receipt_check_list_id:
        return []
    rows = [
        GoodsReceiptCheck(**_copy_fields(c, n))
        for n, c in enumerate(company.receipt_check_list.checks.all(), 1)
    ]
    return [check_out(c) for c in rows]


def receipt_checks_out(r: GoodsReceipt) -> list[dict]:
    return [check_out(c) for c in r.receipt_checks.all()]


def require_receipt_checks(r: GoodsReceipt) -> None:
    """Submit: every Receipt Check answered (a failed one does not stop it)."""
    has_file = attachments.files_of("goods_receipt", r.pk).exists()
    missing = []
    for c in r.receipt_checks.all():
        _settle(c, has_file)
        c.save(update_fields=["passed"])
        if c.passed is None:
            what = "attach the file" if c.kind == QualityCheck.DOCUMENT else "answer it"
            missing.append(f'Receipt Checks: "{c.name}" is not done yet ({what}).')
    if missing:
        raise ValidationError({"receipt_checks": missing})


# --- Inspections made by a submitted receipt ---------------------------------


def _spread(items: list, n: int) -> list:
    """n of the items, spread evenly from the first to the last."""
    if n >= len(items):
        return list(items)
    if n <= 1:
        return items[:1]
    step = (len(items) - 1) / (n - 1)
    return [items[round(i * step)] for i in range(n)]


def make_for_receipt(r: GoodsReceipt, user) -> list[QualityInspection]:
    """After a receipt is submitted: a draft inspection for every batch of each
    checked item (one for the line of an item without batches)."""
    from buying.receipts import _factor

    made = []
    party = r.supplier.party if r.supplier.party_id else None
    extra = extra_checks_for(party, r.receipt_date)
    for ln in r.lines.select_related("item__qc_check_list", "item__item_group").prefetch_related(
        "putaways__batch"
    ):
        item = ln.item
        if not item.qc_required or ln.accepted_qty <= 0:
            continue
        own, where = _list_of(item)
        factor = _factor(item, ln.unit_id)
        by_batch: dict[int | None, Decimal] = defaultdict(lambda: ZERO)
        for p in ln.putaways.all():
            by_batch[p.batch_id] += p.qty * factor
        for batch_id, qty in by_batch.items():
            packages = list(
                Package.objects.filter(
                    voucher_type="goods_receipt", voucher_id=r.pk, item=item, batch_id=batch_id
                )
                .order_by("seq")
                .values_list("pk", flat=True)
            )
            rule = own or extra or QualityCheckList(sample_rule=QualityCheckList.ROOT)
            names = [f"{own.name} ({where})"] if own else []
            if extra:
                names.append(extra.name)
            qi = QualityInspection.objects.create(
                company=r.company,
                branch=r.branch,
                receipt=r,
                receipt_line=ln,
                item=item,
                batch_id=batch_id,
                supplier=r.supplier,
                qty=qty,
                package_count=len(packages),
                sample=_spread(packages, packages_to_open(rule, len(packages))),
                check_list_name=" + ".join(names)[:210],
                checked_by_role=own.checked_by_role if own else None,
                inspection_date=timezone.localdate(),
                created_by=user,
            )
            n = 0
            for lst, source in ((own, where), (extra, f"Supplier extra · {extra and extra.name}")):
                if lst is None:
                    continue
                for c in lst.checks.all():
                    n += 1
                    QualityInspectionCheck.objects.create(
                        inspection=qi,
                        source=source[:110],
                        each_package=c.each_package,
                        **_copy_fields(c, n),
                    )
            made.append(qi)
    if made:
        notify(
            people_with_roles(r.company, "quality", "owner"),
            r.company,
            f"{len(made)} {'batch' if len(made) == 1 else 'batches'} from {r.number} "
            "waiting for QC",
            "\n".join(f"• {qi.item.name}{_batch_words(qi)}" for qi in made),
            f"#/companies/{r.company_id}/quality-inspections?view={made[0].pk}",
        )
    return made


def _list_of(item) -> tuple[QualityCheckList | None, str]:
    """The item's own list, else its group's (or the nearest above): with where from."""
    if item.qc_check_list_id:
        return item.qc_check_list, "Item"
    group, seen = item.item_group, set()
    while group is not None and group.pk not in seen:
        if group.qc_check_list_id:
            return group.qc_check_list, "Item Group"
        seen.add(group.pk)
        group = group.parent
    return None, ""


def _batch_words(qi: QualityInspection) -> str:
    return f", batch {qi.batch.number}" if qi.batch_id else ""


def before_receipt_cancel(r: GoodsReceipt) -> None:
    """A receipt whose batch was inspected cannot be cancelled until the
    inspection is; its drafts are cancelled with it."""
    done = r.inspections.filter(status=QI.SUBMITTED).values_list("number", flat=True)
    if done:
        raise ValidationError(
            {"detail": f"Quality inspection {', '.join(done)} is on this receipt; cancel it first."}
        )
    r.inspections.filter(status=QI.DRAFT).update(
        status=QI.CANCELLED, cancel_reason="The goods receipt was cancelled."
    )


def receipt_inspections(r: GoodsReceipt) -> list[dict]:
    return [
        {
            "id": qi.pk,
            "number": qi.number,
            "status": qi.status,
            "status_label": qi.get_status_display(),
            "result": qi.result,
            "result_label": qi.get_result_display() if qi.result else "",
            "item_name": qi.item.name,
            "batch_number": qi.batch.number if qi.batch_id else "",
        }
        for qi in r.inspections.select_related("item", "batch").exclude(status=QI.CANCELLED)
    ]


def qc_state(r: GoodsReceipt) -> str:
    """For the Goods Receipt list: Waiting, Passed, Failed or "" (no checks)."""
    rows = [qi for qi in r.inspections.all() if qi.status != QI.CANCELLED]
    if not rows:
        return ""
    if any(qi.status == QI.DRAFT for qi in rows):
        return "Waiting"
    return "Failed" if any(qi.result == QI.REJECT for qi in rows) else "Passed"


# --- The inspection's own screen ---------------------------------------------


def _packages(qi: QualityInspection) -> list[dict]:
    rows = Package.objects.filter(
        voucher_type="goods_receipt",
        voucher_id=qi.receipt_id,
        item=qi.item_id,
        batch_id=qi.batch_id,
    ).order_by("seq")
    return [{"id": p.pk, "number": p.number, "qty": _plain(p.qty)} for p in rows]


def inspection_out(qi: QualityInspection, full: bool = True) -> dict:
    out = {
        "id": qi.pk,
        "company": qi.company_id,
        "number": qi.number,
        "status": qi.status,
        "status_label": qi.get_status_display(),
        "inspection_date": qi.inspection_date,
        "receipt": qi.receipt_id,
        "receipt_number": qi.receipt.number,
        "receipt_date": qi.receipt.receipt_date,
        "supplier": qi.supplier_id,
        "supplier_name": qi.supplier.name,
        "branch_name": qi.branch.name,
        "item": qi.item_id,
        "item_name": qi.item.name,
        "item_number": qi.item.item_number,
        "unit_name": qi.item.stock_unit.short_name,
        "batch": qi.batch_id,
        "batch_number": qi.batch.number if qi.batch_id else "",
        "batch_status": qi.batch.status if qi.batch_id else "",
        "batch_status_label": qi.batch.get_status_display() if qi.batch_id else "",
        "qty": _plain(qi.qty),
        "package_count": qi.package_count,
        "check_list_name": qi.check_list_name,
        "checked_by_role_name": qi.checked_by_role.name if qi.checked_by_role_id else "",
        "result": qi.result,
        "result_label": qi.get_result_display() if qi.result else "",
        "remarks": qi.remarks,
        "released_anyway": qi.released_anyway,
        "anyway_reason": qi.anyway_reason,
        "cancel_reason": qi.cancel_reason,
        "submitted_at": qi.submitted_at,
        "submitted_by_name": qi.submitted_by.display_name if qi.submitted_by_id else "",
        "created_by_name": qi.created_by.display_name if qi.created_by_id else "",
    }
    if full:
        out["sample"] = qi.sample
        out["packages"] = _packages(qi)
        out["checks"] = [check_out(c) for c in qi.checks.all()]
        out["receipt_checks"] = [
            {"name": c.name, "passed": c.passed, "note": c.note}
            for c in qi.receipt.receipt_checks.all()
        ]
    else:
        failed = [c for c in qi.checks.all() if c.passed is False]
        out["failed_count"] = len(failed)
    return out


def _rows(company):
    return QualityInspection.objects.filter(company=company).select_related(
        "receipt", "supplier", "branch", "item__stock_unit", "batch", "checked_by_role",
        "submitted_by", "created_by",
    )  # fmt: skip


def _inspection(request, pk: int, lock: bool = False) -> QualityInspection:
    rows = QualityInspection.objects.filter(
        pk=pk, company__in=visible_companies(request.user)
    ).select_related("company")
    if lock:
        rows = rows.select_for_update(of=("self",))
    qi = rows.first()
    if qi is None:
        raise NotFound("No such quality inspection.")
    return _rows(qi.company).prefetch_related("checks").get(pk=qi.pk) if not lock else qi


def _fresh(qi: QualityInspection) -> dict:
    qi = _rows(qi.company).prefetch_related("checks", "receipt__receipt_checks").get(pk=qi.pk)
    return inspection_out(qi)


class InspectionSerializer(serializers.Serializer):
    inspection_date = serializers.DateField(required=False)
    remarks = serializers.CharField(required=False, allow_blank=True, max_length=300)
    sample = serializers.ListField(child=serializers.IntegerField(), required=False)
    result = serializers.ChoiceField(
        choices=["", *dict(QI.RESULTS)], required=False, allow_blank=True
    )
    released_anyway = serializers.BooleanField(required=False)
    anyway_reason = serializers.CharField(required=False, allow_blank=True, max_length=200)
    checks = AnswerSerializer(many=True, required=False)
    submit = serializers.BooleanField(required=False, default=False)


def _has_file(qi: QualityInspection) -> bool:
    return (
        attachments.files_of(KIND, qi.pk).exists()
        or attachments.files_of("goods_receipt", qi.receipt_id).exists()
    )


def _save(qi: QualityInspection, data: dict, user) -> None:
    if "inspection_date" in data:
        if data["inspection_date"] < qi.receipt.receipt_date:
            raise ValidationError(
                {"inspection_date": ["The inspection cannot be before the goods came."]}
            )
        qi.inspection_date = data["inspection_date"]
    if "remarks" in data:
        qi.remarks = data["remarks"].strip()
    if "sample" in data:
        ours = {p["id"] for p in _packages(qi)}
        picked = [pk for pk in dict.fromkeys(data["sample"]) if pk in ours]
        if len(picked) != len(set(data["sample"])):
            raise ValidationError({"sample": ["Pick packages of this batch on this receipt."]})
        if ours and not picked:
            raise ValidationError({"sample": ["Open at least one package."]})
        qi.sample = picked
    if "result" in data:
        qi.result = data["result"]
    if "released_anyway" in data:
        if data["released_anyway"] and not user.is_owner:
            raise PermissionDenied('Only an Owner can "Release Anyway".')
        qi.released_anyway = data["released_anyway"]
    if "anyway_reason" in data:
        qi.anyway_reason = data["anyway_reason"].strip()
    qi.save()
    by_position = {a["position"]: a for a in data.get("checks") or []}
    has_file = _has_file(qi)
    for c in qi.checks.all():
        if c.position in by_position:
            _answer_of(c, by_position[c.position])
        _settle(c, has_file, qi.sample)
        c.save()


def problems(qi: QualityInspection, user) -> list[str]:
    """Why Submit cannot go ahead yet (empty: it may)."""
    out = []
    if qi.checked_by_role_id and not user.is_owner:
        if not user.roles.filter(pk=qi.checked_by_role_id).exists():
            out.append(f"Only the role {qi.checked_by_role.name} submits this inspection.")
    if not qi.result:
        out.append('Pick the result: "Pass Whole Batch" or "Reject Whole Batch".')
    has_photo = (
        attachments.files_of(KIND, qi.pk).exists()
        or attachments.files_of("goods_receipt", qi.receipt_id).exists()
    )
    failed_must = []
    for c in qi.checks.all():
        if c.passed is None:
            if c.kind == QualityCheck.DOCUMENT:
                out.append(f'"{c.name}": attach the file (in Attachments).')
            elif c.each_package:
                out.append(f'"{c.name}": give a result for each package opened.')
            else:
                out.append(f'"{c.name}" is not answered yet.')
        if c.photo and not has_photo:
            out.append(f'"{c.name}" needs a photo: add it in Attachments.')
        if c.passed is False and c.must_pass:
            failed_must.append(c.name)
    if qi.result == QI.PASS and failed_must:
        if not qi.released_anyway:
            out.append(
                f"Must-pass check failed ({', '.join(failed_must)}): the batch cannot pass. "
                'Reject it, or an Owner may tick "Release Anyway" with a reason.'
            )
        elif not user.is_owner:
            out.append('Only an Owner can "Release Anyway".')
        elif not qi.anyway_reason:
            out.append('Give the reason for "Release Anyway".')
    return sorted(set(out), key=out.index)


def _submit(qi: QualityInspection, user) -> None:
    if not may(user, "submit"):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(qi, KIND)
    if found := problems(qi, user):
        raise ValidationError({"detail": found})
    if qi.result == QI.REJECT or not qi.released_anyway:
        qi.released_anyway, qi.anyway_reason = False, ""
    qi.number = numbering.next_document_number(qi.company, KIND, qi.inspection_date, qi.branch)
    qi.status = QI.SUBMITTED
    qi.submitted_at = timezone.now()
    qi.submitted_by = user
    qi.save()
    if qi.batch_id:
        batch = Batch.objects.select_for_update().get(pk=qi.batch_id)
        batch.status = Batch.RELEASED if qi.result == QI.PASS else Batch.REJECTED
        batch.save(update_fields=["status"])
    if qi.result == QI.REJECT:
        failed = [c.name for c in qi.checks.all() if c.passed is False]
        notify(
            people_with_roles(qi.company, "purchase", "owner"),
            qi.company,
            f"Quality rejected: {qi.item.name}{_batch_words(qi)}",
            f"{qi.number} on {qi.receipt.number} from {qi.supplier.name}: "
            f"{_plain(qi.qty)} {qi.item.stock_unit.short_name} rejected."
            + (f"\nFailed: {', '.join(failed)}" if failed else "")
            + (f"\n{qi.remarks}" if qi.remarks else ""),
            f"#/companies/{qi.company_id}/quality-inspections?view={qi.pk}",
        )


def _cancel(qi: QualityInspection, user, reason: str) -> None:
    if not user.is_owner:
        raise PermissionDenied("Only an Owner can cancel a quality inspection.")
    if qi.status == QI.SUBMITTED and qi.batch_id:
        batch = Batch.objects.select_for_update().get(pk=qi.batch_id)
        batch.status = Batch.QUARANTINE
        batch.save(update_fields=["status"])
    qi.status = QI.CANCELLED
    qi.cancel_reason = reason[:200]
    qi.save()


SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("inspection_date")],
    "receipt": ["receipt__number"],
    "supplier": ["supplier__name"],
    "item": ["item__name", "item__item_number"],
    "batch": ["batch__number"],
    "result": [paging.choice_search("result", QI.RESULTS)],
    "status": [paging.choice_search("status", QI.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "inspection_date",
    "receipt": "receipt__number",
    "supplier": "supplier__name",
    "item": "item__name",
    "batch": "batch__number",
    "result": "result",
    "status": "status",
}


class ListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&page=N: the company's inspections,
    oldest drafts first in the Waiting view."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        rows = _rows(company).prefetch_related("checks")
        view = request.query_params.get("view", "all")
        if view in dict(QI.STATUSES):
            rows = rows.filter(status=view)
        if receipt := request.query_params.get("receipt"):
            rows = rows.filter(receipt=receipt)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(item__name__icontains=word)
                | Q(batch__number__icontains=word)
                | Q(receipt__number__icontains=word)
                | Q(supplier__name__icontains=word)
            )
        then = ("inspection_date", "pk") if view == QI.DRAFT else ("-inspection_date", "-pk")
        if "page" in request.query_params:
            return Response(
                paging.entry_page(
                    rows,
                    request.query_params,
                    lambda shown: [inspection_out(qi, full=False) for qi in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=then,
                )
            )
        return Response([inspection_out(qi, full=False) for qi in rows.order_by(*then)[:1000]])


class DetailView(APIView):
    """GET one inspection; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_fresh(_inspection(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        qi = _inspection(request, pk, lock=True)
        if qi.status != QI.DRAFT:
            raise ValidationError({"detail": "A submitted inspection cannot be changed."})
        serializer = InspectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(qi, data, request.user)
        if data.get("submit"):
            _submit(qi, request.user)
        return Response(_fresh(qi), status=status.HTTP_200_OK)


class SubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        qi = _inspection(request, pk, lock=True)
        if qi.status != QI.DRAFT:
            raise ValidationError({"detail": "This inspection is not a draft."})
        _submit(qi, request.user)
        return Response(_fresh(qi))


class CancelView(APIView):
    """POST {reason} (Owner): the batch goes back to Quarantine."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "view")
        qi = _inspection(request, pk, lock=True)
        if qi.status == QI.CANCELLED:
            raise ValidationError({"detail": "This inspection is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(qi, request.user, reason)
        return Response(_fresh(qi))


def _find(request, pk: int) -> attachments.Found:
    if not may(request.user, "view"):
        raise attachments.NotFound("No such quality inspection.")
    qi = _inspection(request, pk)
    return attachments.Found(qi, may(request.user, "create"))


# The Attachments box (the supplier's certificate of analysis, lab report, photos of the
# bags) is registered in buying/attachments.py, right after the Goods Receipt.
