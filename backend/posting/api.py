"""What a document posted: its GL entries and stock moves, and the "Ledger
Posting" section every entry screen shows once saved (Sidharth, 2026-11-17)."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from core.api import EDIT, VIEW, Signed, _check
from core.companies import visible_companies
from core.models import Company, ItemGroup, ItemGroupAccount, Ledger, Package, WarehouseLocation
from core.notifications import notify
from posting import accounts
from posting.models import GLEntry, StockMove
from posting.service import money

ZERO = Decimal("0")


def ledger_row(ledger: Ledger | None, debit=ZERO, credit=ZERO, missing: str = "") -> dict:
    """One line of the "Ledger Posting" section. With no ledger, `missing` says
    which ledger is not set yet."""
    return {
        "ledger": ledger.pk if ledger else None,
        "ledger_name": ledger.name if ledger else missing,
        "group_name": ledger.group.name if ledger else "",
        "debit": str(money(debit)),
        "credit": str(money(credit)),
        "missing": ledger is None,
    }


def preview(rows: list[dict], note: str = "") -> dict:
    """What Submit will post, for a draft."""
    return {"posted": False, "reversed": False, "rows": rows, "note": note}


def posted(voucher_type: str, voucher_id: int) -> dict:
    """What a submitted entry posted, one line per ledger, debits first."""
    entries = GLEntry.objects.filter(voucher_type=voucher_type, voucher_id=voucher_id)
    sums: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for e in entries.filter(is_reversal=False):
        sums[e.ledger_id][0] += e.debit
        sums[e.ledger_id][1] += e.credit
    ledgers = Ledger.objects.select_related("group").in_bulk(list(sums))
    rows = [ledger_row(ledgers[k], d, c) for k, (d, c) in sums.items()]
    rows.sort(key=lambda r: (r["debit"] == "0.00", r["ledger_name"].lower()))
    return {
        "posted": True,
        "reversed": entries.filter(is_reversal=True).exists(),
        "rows": rows,
        "note": "",
    }


class AskSerializer(serializers.Serializer):
    group = serializers.IntegerField()
    document = serializers.CharField(max_length=120)
    # The ledgers this entry needs ("Stock Ledger", ...): a goods receipt does
    # not need the Sales Ledger, so the notice does not ask for it.
    needs = serializers.ListField(child=serializers.CharField(max_length=60), required=False)


class AskLedgersView(APIView):
    """POST {group, document}: "Ask to set" on the missing-ledgers popup, for a
    person who may not change item groups. Everyone in the company whose role may
    change masters gets a notice under the bell, linking to the item group."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, VIEW)
        company = visible_companies(request.user).filter(pk=pk).first()
        if company is None:
            raise NotFound("No such company.")
        serializer = AskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        group = ItemGroup.objects.filter(pk=serializer.validated_data["group"]).first()
        if group is None:
            raise NotFound("No such item group.")
        missing = _missing_of(company, group)
        needs = serializer.validated_data.get("needs")
        if needs:
            missing = [label for label in missing if label in needs]
        if not missing:
            done = f"The ledgers of {group.name} are set now. Submit again."
            raise ValidationError({"detail": done})
        people = [u for u in _may_change_masters(company) if u.pk != request.user.pk]
        if not people:
            raise ValidationError({"detail": "Nobody else may change masters. Ask an Owner."})
        document = serializer.validated_data["document"]
        notify(
            people,
            company,
            f"Set ledgers on item group {group.name}",
            f"{request.user.display_name} could not submit {document}.\n\n"
            + "\n".join(f"• {label} of {group.name} not set" for label in missing)
            + f"\n\nCompany: {company.name}",
            f"#/item-groups?form={group.pk}&at=ledgers",
        )
        return Response({"asked": len(people)})


def _missing_of(company: Company, group: ItemGroup) -> list[str]:
    row = ItemGroupAccount.objects.filter(group=group, company=company).first()
    return [
        label
        for key, label in accounts.ACCOUNT_LABELS.items()
        if row is None or getattr(row, f"{key}_ledger_id") is None
    ]


def _may_change_masters(company: Company):
    return [
        u
        for u in User.objects.filter(is_active=True).prefetch_related("companies", "roles")
        if u.can(EDIT)
        and (u.is_owner or not u.companies.exists() or u.companies.filter(pk=company.pk).exists())
    ]


class PostingsView(APIView):
    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        kind = request.query_params.get("voucher_type", "")
        try:
            pk = int(request.query_params.get("voucher_id", ""))
        except ValueError:
            return Response({"gl": [], "stock": []})
        gl = GLEntry.objects.filter(voucher_type=kind, voucher_id=pk).select_related("ledger")
        stock = StockMove.objects.filter(voucher_type=kind, voucher_id=pk).select_related(
            "item", "location__parent", "batch"
        )
        return Response(
            {
                "gl": [
                    {
                        "date": e.date,
                        "ledger": e.ledger_id,
                        "ledger_name": e.ledger.name,
                        "debit": e.debit,
                        "credit": e.credit,
                        "is_reversal": e.is_reversal,
                    }
                    for e in gl
                ],
                "stock": [
                    {
                        "date": m.date,
                        "item_number": m.item.item_number,
                        "item_name": m.item.name,
                        "location": str(m.location),
                        "batch": m.batch.number if m.batch_id else "",
                        "qty": m.qty,
                        "rate": m.rate,
                        "value": m.value,
                        "is_reversal": m.is_reversal,
                    }
                    for m in stock
                ],
            }
        )


class BinContentsView(APIView):
    """What is in a bin, rack or area now: each item and batch with its quantity, and
    the bags or boxes kept there. Opened by scanning the QR code on a bin label
    (Sidharth, 2026-11-15)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        place = (
            WarehouseLocation.objects.filter(
                pk=pk, branch__company__in=visible_companies(request.user)
            )
            .select_related("branch__company", "parent")
            .first()
        )
        if place is None:
            raise NotFound("No such bin.")
        places = [place, *place.children.all()]  # a rack shows its bins
        stock = (
            StockMove.objects.filter(location__in=places)
            .values(
                "location",
                "item",
                "item__name",
                "item__item_number",
                "item__stock_unit__short_name",
                "batch",
                "batch__number",
                "batch__expiry_date",
                "batch__status",
            )
            .annotate(qty=Sum("qty"))
            .exclude(qty=0)
            .order_by("item__name", "batch__number")
        )
        names = {p.pk: str(p) for p in places}
        bags = Package.objects.filter(
            location__in=places, status__in=(Package.IN_STOCK, Package.PART_USED)
        ).select_related("item", "batch", "item__stock_unit")
        return Response(
            {
                "id": place.pk,
                "code": f"LOC-{place.pk:06d}",
                "name": str(place),
                "kind": place.kind,
                "kind_label": place.get_kind_display(),
                "purpose_label": place.get_purpose_display() if place.purpose else "",
                "branch_name": place.branch.name,
                "company": place.branch.company_id,
                "company_name": place.branch.company.name,
                "stock": [
                    {
                        "location_name": names[s["location"]],
                        "item_name": s["item__name"],
                        "item_number": s["item__item_number"],
                        "batch": s["batch__number"] or "",
                        "batch_id": s["batch"],
                        "expiry_date": s["batch__expiry_date"],
                        "batch_status": s["batch__status"] or "",
                        "qty": str(s["qty"]),
                        "unit_name": s["item__stock_unit__short_name"],
                    }
                    for s in stock
                ],
                "packages": [
                    {
                        "number": k.number,
                        "kind_label": k.get_kind_display(),
                        "location_name": names[k.location_id],
                        "item_name": k.item.name,
                        "batch": k.batch.number if k.batch_id else "",
                        "batch_id": k.batch_id,
                        "left_qty": str(k.left_qty),
                        "unit_name": k.item.stock_unit.short_name,
                        "status_label": "Rejected by quality"
                        if k.quality_held
                        else k.get_status_display(),
                        "held": k.quality_held,
                        "voucher_number": k.voucher_number,
                    }
                    for k in bags
                ],
            }
        )


# The entries that move stock, and what the "Stock Entries" box may be asked for
# (Sidharth, 2026-12-02: "with ledger entries ... also stock entries ... with value").
# A transfer moves under three voucher types: out of From, into To's In Transit, and
# from In Transit into To's bins on Receive.
STOCK_KINDS = {
    "goods_receipt",
    "purchase_return",
    "delivery_note",
    "credit_note",
    "stock_transfer",
    "stock_transfer_in",
    "stock_transfer_receipt",
    "stock_receipt",
    "stock_delivery",
    "opening_stock",
    "own_use",
    "stock_adjustment",
    "bill_of_entry",
    "bill_of_entry_out",
    "material_issue",
    "material_return",
    "production_entry",
}
# Invoices move no stock themselves: the box names the entries that did.
MOVED_BY = {"purchase_invoice": "goods_receipt", "sales_invoice": "delivery_note"}
PAGES = {"goods_receipt": "goods-receipts", "delivery_note": "delivery-notes"}
KIND_NAMES = {"goods_receipt": "Goods Receipt", "delivery_note": "Delivery Note"}


def _place(m: StockMove) -> str:
    """ "Sankrail-2 › A-03": the branch, then the bin or area (an area named after
    its branch, like "Sankrail-2 Store", reads alone)."""
    name = m.location.name
    branch = m.branch.name
    return name if name.lower().startswith(branch.lower()) else f"{branch} › {name}"


def stock_entries(company: Company, kinds: list[str], pk: int) -> dict:
    moves = (
        StockMove.objects.filter(company=company, voucher_type__in=kinds, voucher_id=pk)
        .select_related("item__stock_unit", "location", "branch", "batch")
        .order_by("id")
    )
    rows = [
        {
            "item_name": m.item.name,
            "item_number": m.item.item_number,
            "hsn": m.item.hsn,
            "place": _place(m),
            "batch": m.batch.number if m.batch_id else "",
            "batch_id": m.batch_id,
            "qty_in": str(m.qty) if m.qty > 0 else "",
            "qty_out": str(-m.qty) if m.qty < 0 else "",
            "unit": m.item.stock_unit.short_name,
            "rate": str(m.rate) if m.valued else "",
            "value": str(abs(m.value)) if m.valued else "",
            "valued": m.valued,
        }
        for m in moves
        if not m.is_reversal
    ]
    return {
        "posted": bool(rows),
        "reversed": any(m.is_reversal for m in moves),
        "rows": rows,
        "moved_by": [],
        "recosts": recosts(company, kinds, pk),
    }


def recosts(company: Company, kinds: list[str], pk: int) -> list[dict]:
    """Issues costed again because a receipt was entered late (posting/recost.py):
    those this entry caused, and those of this entry's own issues."""
    from django.db.models import Q

    from posting.models import StockRecost
    from posting.reports import entry

    found = (
        StockRecost.objects.filter(company=company)
        .filter(
            Q(cause_type__in=kinds, cause_id=pk)
            | Q(issue__voucher_type__in=kinds, issue__voucher_id=pk)
        )
        .select_related("issue", "item__stock_unit")
        .order_by("date", "id")
    )
    out = []
    for rc in found:
        gl = GLEntry.objects.filter(
            voucher_type="stock_recost", voucher_id=rc.pk, is_reversal=False
        )
        out.append(
            {
                "id": rc.pk,
                "number": rc.number,
                "date": rc.date,
                "item_name": rc.item.name,
                "qty": str(-rc.issue.qty),
                "unit": rc.item.stock_unit.short_name,
                "issue": entry(rc.issue.voucher_type, rc.issue.voucher_id, rc.issue.voucher_no),
                "cause": entry(rc.cause_type, rc.cause_id, rc.cause_no),
                "cost_was": str(rc.cost_was),
                "cost_now": str(rc.cost_now),
                "difference": str(rc.cost_now - rc.cost_was),
                "cancelled": rc.cancelled_at is not None,
                "posting": [
                    {"ledger_name": e.ledger.name, "debit": str(e.debit), "credit": str(e.credit)}
                    for e in gl.select_related("ledger")
                ],
            }
        )
    return out


def moving_docs(company: Company, kind: str, pk: int):
    """The goods receipts (or delivery notes) an invoice billed."""
    if kind == "purchase_invoice":
        from buying.models import GoodsReceipt, PurchaseInvoiceLine

        billed = PurchaseInvoiceLine.objects.filter(invoice_id=pk)
        docs = GoodsReceipt.objects.filter(
            company=company, pk__in=billed.values("receipt_line__receipt_id")
        )
    else:
        from selling.models import DeliveryNote, SalesInvoiceLine

        billed = SalesInvoiceLine.objects.filter(invoice_id=pk)
        docs = DeliveryNote.objects.filter(
            company=company, pk__in=billed.values("note_line__note_id")
        )
    return docs.order_by("id")


def _moved_by(company: Company, kind: str, pk: int) -> list[dict]:
    """The goods receipts (or delivery notes) an invoice billed, with what each moved."""
    source = MOVED_BY[kind]
    out = []
    for d in moving_docs(company, kind, pk):
        moves = StockMove.objects.filter(
            voucher_type=source, voucher_id=d.pk, is_reversal=False
        ).select_related("item__stock_unit")
        units: dict[str, Decimal] = defaultdict(lambda: ZERO)
        value = ZERO
        for m in moves:
            units[m.item.stock_unit.short_name] += abs(m.qty)
            if m.valued:
                value += m.value
        out.append(
            {
                "id": d.pk,
                "number": d.number or "",
                "kind": KIND_NAMES[source],
                "page": PAGES[source],
                "qty": " + ".join(f"{q.normalize():f} {u}" for u, q in units.items()),
                "value": str(money(value)),
            }
        )
    return out


class StockEntriesView(APIView):
    """GET ?kind=goods_receipt&id=5: the "Stock Entries" box of an entry: each stock
    move it posted (item, place, batch, in or out, rate, value). An invoice answers
    with the receipts or delivery notes that moved its goods instead."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = visible_companies(request.user).filter(pk=pk).first()
        if company is None:
            raise NotFound("No such company.")
        kind = request.query_params.get("kind", "")
        try:
            entry = int(request.query_params.get("id", ""))
        except ValueError:
            raise ValidationError({"detail": "Give the entry's id."}) from None
        if kind in MOVED_BY:
            return Response(
                {
                    "posted": False,
                    "reversed": False,
                    "rows": [],
                    "moved_by": _moved_by(company, kind, entry),
                    "recosts": [],
                }
            )
        if kind not in STOCK_KINDS:
            raise ValidationError({"detail": "This entry moves no stock."})
        kinds = [kind]
        if kind == "stock_transfer":
            kinds = ["stock_transfer", "stock_transfer_in", "stock_transfer_receipt"]
        if kind == "bill_of_entry":  # an ex-bond bill: out of bond, into the bins
            kinds = ["bill_of_entry_out", "bill_of_entry"]
        return Response(stock_entries(company, kinds, entry))


class CostFollowView(APIView):
    """GET companies/<id>/cost-follow/?kind=purchase_invoice&id=5: the "Where The
    Extra Cost Went" box (Sidharth, 2026-12-11, preview cost-follows-goods/1):
    where a bill's (or duty's, or a note's) difference from the receipt value
    went, place by place."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from posting.models import CostFollow
        from posting.reports import entry, short_bin

        _check(request, VIEW)
        company = visible_companies(request.user).filter(pk=pk).first()
        if company is None:
            raise NotFound("No such company.")
        kind = request.query_params.get("kind", "")
        try:
            doc = int(request.query_params.get("id", ""))
        except ValueError:
            raise ValidationError({"detail": "Give the entry's id."}) from None
        rows = (
            CostFollow.objects.filter(voucher_type=kind, voucher_id=doc, ledger__company=company)
            .select_related(
                "ledger", "lot__move__location", "lot__move__branch", "lot__item__stock_unit",
                "move__location", "move__item__stock_unit",
            )
            .order_by("move__date", "id")
        )  # fmt: skip
        out = []
        for r in rows:
            if r.lot_id:
                m = r.lot.move
                where = f"Still in stock · {m.branch.name} · {short_bin(m.location)}"
                unit = r.lot.item.stock_unit.short_name
            else:
                m = r.move
                sent = (
                    "Sent, not yet billed"
                    if r.ledger.system_code == accounts.GOODS_DELIVERED_NOT_BILLED
                    else "Sold and billed"
                )
                where = {
                    "delivery_note": sent,
                    "own_use": "Used up (Own Use)",
                    "stock_adjustment": "Shortage (Stock Adjustment)",
                    "material_issue": "Issued to production",
                }.get(m.voucher_type, "Used")
                unit = m.item.stock_unit.short_name
            out.append(
                {
                    "where": where,
                    "entry": entry(m.voucher_type, m.voucher_id, m.voucher_no),
                    "date": m.date,
                    "qty": str(r.qty),
                    "unit": unit,
                    "value": str(r.value),
                    "ledger_name": r.ledger.name,
                }
            )
        return Response({"rows": out})
