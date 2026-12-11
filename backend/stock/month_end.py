"""Month-End Consumables (Entry › Stock; Sidharth, 2026-12-11, preview
mockups/consumables/5): consumables are booked as used when they come in, so
day to day nobody has to issue them. At month end the stores people count
them; this list shows each consumable of a branch (opening, received, issued,
in books) and "Make Consumption Entry" turns the counts into one draft Own Use,
"Month-end consumption, <Month YYYY>", for the difference. That entry moves
quantity only (no books entry) and a person submits it as usual. A bell on the
1st of each month reminds the Stores people of each branch holding consumables.

Who may do what: the stock rights (stock.view to read, stock.create to make the
draft)."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _plain
from core.api import Signed
from core.models import Branch, Company, Item, ItemGroup, Notification, SalesPerson
from posting.models import StockMove
from stock.models import OwnUse
from stock.own_use import _check, _fresh, _save
from stock.transfers import _branch, _company, _unit_name
from tenancy.context import tenant_atomic

ZERO = Decimal("0")


def month_of(text: str | None, today: date | None = None) -> date:
    """The first day of the month "YYYY-MM"; by default last month (the count
    is made just after a month ends)."""
    if text:
        try:
            year, month = (int(x) for x in text.split("-")[:2])
            return date(year, month, 1)
        except ValueError as err:
            raise ValidationError({"month": ["Give the month as YYYY-MM."]}) from err
    today = today or timezone.localdate()
    first = today.replace(day=1)
    return (first.replace(year=first.year - 1, month=12) if first.month == 1
            else first.replace(month=first.month - 1))  # fmt: skip


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def label(first: date) -> str:
    return f"{first:%B %Y}"


def reason(first: date) -> str:
    return f"Month-end consumption, {label(first)}"


def _live(moves):
    """Moves that still stand: a cancelled entry and its reversal both left out."""
    reversed_ = StockMove.objects.filter(
        voucher_type=OuterRef("voucher_type"), voucher_id=OuterRef("voucher_id"), is_reversal=True
    )
    return moves.filter(is_reversal=False).exclude(Exists(reversed_))


def rows(company: Company, branch: Branch, first: date, group: int | None = None) -> list[dict]:
    """Each consumable with stock or movement in the branch: opening on the 1st,
    received and issued in the month, and what the books hold at its end."""
    last = month_end(first)
    moves = _live(
        StockMove.objects.filter(
            company=company, branch=branch, item__consumable=True, date__lte=last
        )
    )
    if group:
        tree = {group}
        parents = dict(ItemGroup.objects.values_list("pk", "parent_id"))
        grew = True
        while grew:
            more = {pk for pk, parent in parents.items() if parent in tree} - tree
            tree |= more
            grew = bool(more)
        moves = moves.filter(item__item_group_id__in=tree)
    sums: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for r in moves.values("item").annotate(
        before=Sum("qty", filter=Q(date__lt=first)),
        came=Sum("qty", filter=Q(date__gte=first, qty__gt=0)),
        went=Sum("qty", filter=Q(date__gte=first, qty__lt=0)),
    ):
        sums[r["item"]] = [r["before"] or ZERO, r["came"] or ZERO, -(r["went"] or ZERO)]
    items = Item.objects.select_related("item_group", "stock_unit").in_bulk(list(sums))
    out = []
    for pk, (opening, received, issued) in sums.items():
        books = opening + received - issued
        if not (opening or received or issued):
            continue
        item = items[pk]
        out.append(
            {
                "item": pk,
                "item_number": item.item_number,
                "item_name": item.name,
                "item_group": item.item_group.name if item.item_group else "",
                "unit": item.stock_unit_id,
                "unit_name": _unit_name(item.stock_unit),
                "opening": _plain(opening),
                "received": _plain(received),
                "issued": _plain(issued),
                "books": _plain(books),
            }
        )
    out.sort(key=lambda r: (r["item_group"].lower(), r["item_name"].lower()))
    return out


def saved_draft(company: Company, branch: Branch, first: date) -> OwnUse | None:
    """The month's consumption entry already made and not yet submitted."""
    return (
        OwnUse.objects.filter(
            company=company, branch=branch, status=OwnUse.DRAFT, reason=reason(first)
        )
        .order_by("-id")
        .first()
    )


def _done(company: Company, branch: Branch, first: date) -> OwnUse | None:
    return (
        OwnUse.objects.filter(
            company=company, branch=branch, status=OwnUse.SUBMITTED, reason=reason(first)
        )
        .order_by("-id")
        .first()
    )


class MonthEndView(APIView):
    """GET ?branch=ID&month=YYYY-MM&group=ID: the list. POST {branch, month,
    counts: [{item, counted}]}: the draft Own Use for what was used."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        branches = list(
            Branch.objects.filter(company=company, no_stock=False, is_active=True).order_by("name")
        )
        first = month_of(request.query_params.get("month"))
        out = {
            "company_name": company.name,
            "month": f"{first:%Y-%m}",
            "month_label": label(first),
            "date": month_end(first),
            "branches": [{"id": b.pk, "name": b.name} for b in branches],
            "rows": [],
            "draft": None,
            "submitted": None,
        }
        want = request.query_params.get("branch")
        branch = _branch(company, want, "branch") if want else (branches[0] if branches else None)
        if branch is None:
            return Response(out)
        group = request.query_params.get("group")
        out["branch"] = branch.pk
        out["branch_name"] = branch.name
        out["rows"] = rows(company, branch, first, int(group) if group else None)
        if draft := saved_draft(company, branch, first):
            out["draft"] = {"id": draft.pk}
        if done := _done(company, branch, first):
            out["submitted"] = {"id": done.pk, "number": done.number}
        return Response(out)

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        data = MakeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        branch = _branch(company, data["branch"], "branch")
        first = month_of(data["month"])
        if draft := saved_draft(company, branch, first):
            # Never a second one (Open Saved Draft, Sidharth 2026-11-28).
            return Response({**_fresh(draft), "existing": True})
        books = {r["item"]: (r, Decimal(r["books"])) for r in rows(company, branch, first)}
        errors, lines = [], []
        for c in data["counts"]:
            if c["item"] not in books:
                errors.append("A counted item is not a consumable of this branch.")
                continue
            row, held = books[c["item"]]
            if c["counted"] > held:
                errors.append(
                    f"{row['item_name']}: {_plain(c['counted'])} counted is more than the "
                    f"{row['books']} in the books. A gain is a Stock Adjustment (Owner only)."
                )
                continue
            used = held - c["counted"]
            if used:
                lines.append({"item": c["item"], "unit": row["unit"], "qty": used})
        if errors:
            raise ValidationError({"counts": errors})
        if not lines:
            raise ValidationError({"counts": ["Nothing was used: every count matches the books."]})
        last = month_end(first)
        e = OwnUse(company=company, created_by=request.user)
        _save(
            e,
            {
                "branch": branch.pk,
                "area": None,
                "entry_date": min(last, timezone.localdate()),
                "reason": reason(first),
                "notes": "Made from Month-End Consumables: what the books held less what was "
                "counted.",
                "lines": lines,
            },
        )
        return Response(_fresh(e), status=201)


class CountSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    counted = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))


class MakeSerializer(serializers.Serializer):
    branch = serializers.IntegerField()
    month = serializers.CharField()
    counts = CountSerializer(many=True)


# The bell on the 1st ---------------------------------------------------------------


def remind(now) -> int:
    """On the 1st of each month (from 8 am), ring the bell once per branch that
    holds consumables, for the Stores people looking after it (else everyone
    with the Stores role there). Run every hour (run_scheduled)."""
    from core.notifications import notify, people_with_roles

    local = timezone.localtime(now)
    if local.day != 1 or local.hour < 8:
        return 0
    first = month_of(None, local.date())
    sent = 0
    held = (
        _live(StockMove.objects.filter(item__consumable=True, date__lte=month_end(first)))
        .values("company", "branch")
        .annotate(q=Sum("qty"))
        .exclude(q=0)
    )
    for row in held:
        branch = Branch.objects.select_related("company").get(pk=row["branch"])
        company = branch.company
        title = f"Count the consumables of {branch.name} for {label(first)}"
        if Notification.objects.filter(company=company, title=title).exists():
            continue
        people = [
            p.user
            for p in SalesPerson.objects.filter(is_stores=True, stores=branch, user__is_active=True)
        ] or people_with_roles(company, "storekeeper")
        if not people:
            continue
        notify(
            people,
            company,
            title,
            "Open Entry › Stock › Month-End Consumables, type what is counted and press "
            '"Make Consumption Entry": it makes the month\'s quantity-only Own Use for what '
            "was used.",
            f"#/companies/{company.pk}/month-end-consumables?branch={branch.pk}"
            f"&month={first:%Y-%m}",
        )
        sent += 1
    return sent
