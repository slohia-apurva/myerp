"""Production Plan (Sidharth, 2026-12-12, preview 8 in mockups/manufacturing).

A project order often wants several products at once, and some of them share
materials or are made from each other (a gift box made of three teas). One plan
lists all the products; the system opens each product's BOM version (the line's,
or the default for products found inside others), goes down every level, adds up
what the products need together and compares it with the branch's stock and open
orders:

    Needed     = To Make x BOM qty (loss included), over every product using it
    Free       = In Stock - Held For Other Orders (as the Stock Check reserves)
    Shortage   = Needed - Free - Coming In (open POs, transfers, manufacturing orders)

"Use free stock of finished products first" lets free finished goods count before
anything is made. The plan holds and posts nothing; "Create" makes draft
manufacturing orders (inner products first) and draft purchase orders for the
bought shortages (one per preferred supplier), so the usual approval still happens.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_CEILING, Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import planning
from core import numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Item, ItemUnit, Ledger
from manufacturing import orders as mfg
from manufacturing.boms import CUSTOMER, MANUFACTURED, factor, source
from manufacturing.issues import _company
from manufacturing.models import Bom, ManufacturingOrder, ProductionPlan, ProductionPlanLine
from selling.models import SalesOrder
from selling.stock import on_hand
from tenancy.context import tenant_atomic

KIND = "production_plan"
ZERO = Decimal("0")
MAX_LEVELS = 8


def _plain(value) -> str:
    return planning._plain(value)


def _check(request, action: str) -> None:
    mfg._check(request, action)


def _short(unit) -> str:
    return unit.short_name or unit.name


def _stock_qty(item: Item, qty: Decimal, unit_id: int) -> Decimal:
    return qty * (factor(item, unit_id) or Decimal(1))


# Working it out ------------------------------------------------------------------------


def explode(plan: ProductionPlan) -> dict:
    """The plan's products at every level and the materials they need together,
    against the branch's stock and open orders, all in stock units."""
    branch = plan.branch
    lines = list(plan.lines.select_related("item__stock_unit", "bom", "unit"))
    ordered: dict[int, Decimal] = defaultdict(lambda: ZERO)
    boms: dict[int, Bom] = {}
    items: dict[int, Item] = {}
    for ln in lines:
        ordered[ln.item_id] += _stock_qty(ln.item, ln.qty, ln.unit_id)
        boms.setdefault(ln.item_id, ln.bom)
        items[ln.item_id] = ln.item

    # The products to make, parents before the products inside them.
    order: list[int] = []
    seen: set[int] = set()
    circle: set[int] = set()

    def visit(item_id: int, path: tuple, depth: int) -> None:
        if item_id in path or depth > MAX_LEVELS:
            circle.add(item_id)
            return
        if item_id in seen:
            return
        seen.add(item_id)
        for bl in boms[item_id].lines.select_related("item__stock_unit"):
            code, sub = source(bl.item)
            if code == MANUFACTURED and sub is not None:
                boms.setdefault(bl.item_id, sub)
                items[bl.item_id] = bl.item
                visit(bl.item_id, (*path, item_id), depth + 1)
        order.append(item_id)

    for item_id in list(ordered):
        visit(item_id, (), 0)
    order.reverse()  # post-order reversed: a product before what goes into it
    # Free stock of the products, when it is to count first.
    product_ids = list(boms)
    have = on_hand(product_ids, branch)
    held = planning.reserved(branch, product_ids)

    inside: dict[int, Decimal] = defaultdict(lambda: ZERO)
    inside_of: dict[int, list[str]] = defaultdict(list)
    products, made = [], {}
    needs: dict[int, dict] = {}
    for item_id in order:
        item, bom = items[item_id], boms[item_id]
        total = ordered[item_id] + inside[item_id]
        free = max(have.get(item_id, ZERO) - held.get(item_id, ZERO), ZERO)
        use = min(free, total) if plan.use_free_stock else ZERO
        to_make = total - use
        made[item_id] = to_make
        products.append(
            {
                "item": item_id,
                "item_name": item.name,
                "item_number": item.item_number,
                "bom": bom.pk,
                "bom_number": bom.number,
                "bom_version": bom.version,
                "ordered": _plain(ordered[item_id]),
                "inside": _plain(inside[item_id]),
                "inside_of": sorted(set(inside_of[item_id])),
                "total": _plain(total),
                "free": _plain(free),
                "from_stock": _plain(use),
                "to_make": _plain(to_make),
                "unit_name": _short(item.stock_unit),
                "circle": item_id in circle,
            }
        )
        if to_make <= 0:
            continue
        for r in mfg.bom_lines(bom, item, to_make, item.stock_unit_id):
            mat = r["item"]
            qty = _stock_qty(mat, r["required"], r["unit"].pk)
            code, sub = source(mat)
            if code == MANUFACTURED and sub is not None and mat.pk in items:
                inside[mat.pk] += qty
                inside_of[mat.pk].append(item.name)
                continue
            row = needs.setdefault(
                mat.pk, {"item": mat, "code": code, "qty": ZERO, "uses": defaultdict(lambda: ZERO)}
            )
            row["qty"] += qty
            row["uses"][item.name] += qty
    return {"products": products, "made": made, "items": items, "boms": boms,
            "materials": _materials(plan, needs)}  # fmt: skip


SOURCE_NAMES = {MANUFACTURED: "Manufactured", CUSTOMER: "Customer's", "purchased": "Purchased"}


def _materials(plan: ProductionPlan, needs: dict[int, dict]) -> list[dict]:
    branch = plan.branch
    ids = list(needs)
    have = on_hand(ids, branch)
    held = planning.reserved(branch, ids)
    coming = planning.incoming(branch, ids)
    rows = []
    for item_id, x in needs.items():
        item = x["item"]
        # A whole shipper or box for a part of one; others to three decimals.
        step = Decimal("1") if _whole(item) else Decimal("0.001")
        x["qty"] = (x["qty"] / step).to_integral_value(ROUND_CEILING) * step
        stock, keep = have.get(item_id, ZERO), held.get(item_id, ZERO)
        free = max(stock - keep, ZERO)
        on_way = coming.get(item_id, ZERO)
        short = max(x["qty"] - free - on_way, ZERO)
        if x["qty"] <= free:
            state = "in_stock"
        elif short <= 0:
            state = "coming"
        elif x["code"] == CUSTOMER:
            state = "ask_customer"
        elif x["code"] == MANUFACTURED:
            state = "no_bom"
        else:
            state = "short"
        rows.append(
            {
                "item": item_id,
                "item_name": item.name,
                "item_number": item.item_number,
                "group_name": item.item_group.name if item.item_group_id else "",
                "source": SOURCE_NAMES.get(x["code"], "Purchased"),
                "needed": _plain(x["qty"]),
                "in_stock": _plain(stock),
                "held": _plain(keep),
                "free": _plain(free),
                "coming": _plain(on_way),
                "shortage": _plain(short),
                "unit_name": _short(item.stock_unit),
                "state": state,
                "used_by": [
                    {"name": n, "qty": _plain(q.quantize(Decimal("0.001")))}
                    for n, q in sorted(x["uses"].items())
                ],
                "supplier_name": item.preferred_supplier.name if item.preferred_supplier_id else "",
            }
        )
    rows.sort(key=lambda r: (r["group_name"].lower(), r["item_name"].lower()))
    return rows


# Out ----------------------------------------------------------------------------------


def plan_out(p: ProductionPlan, report: bool = True) -> dict:
    data = {
        "id": p.pk,
        "company": p.company_id,
        "number": p.number,
        "name": p.name,
        "plan_date": p.plan_date,
        "branch": p.branch_id,
        "branch_name": p.branch.name,
        "customer": p.customer_id,
        "customer_name": p.customer.name if p.customer_id else "",
        "sales_order": p.sales_order_id,
        "sales_order_number": p.sales_order.number if p.sales_order_id else "",
        "needed_by": p.needed_by,
        "notes": p.notes,
        "use_free_stock": p.use_free_stock,
        "product_count": p.lines.count(),
        "created_by_name": p.created_by.display_name if p.created_by_id else "",
        "created_at": p.created_at,
    }
    if not report:
        return data
    data["lines"] = [
        {
            "position": ln.position,
            "item": ln.item_id,
            "item_name": ln.item.name,
            "item_number": ln.item.item_number,
            "bom": ln.bom_id,
            "bom_number": ln.bom.number,
            "bom_version": ln.bom.version,
            "bom_default": ln.bom.is_default,
            "qty": _plain(ln.qty),
            "unit": ln.unit_id,
            "unit_name": _short(ln.unit),
            "due_date": ln.due_date,
        }
        for ln in p.lines.select_related("item", "bom", "unit")
    ]
    work = explode(p)
    data["products"] = work["products"]
    data["materials"] = work["materials"]
    mos = ManufacturingOrder.objects.filter(pk__in=p.made.get("mos", [])).select_related(
        "item", "unit"
    )
    from buying.models import PurchaseOrder

    pos = PurchaseOrder.objects.filter(pk__in=p.made.get("pos", [])).select_related("supplier")
    data["made_mos"] = [
        {"id": m.pk, "number": m.number, "status_label": m.get_status_display(),
         "item_name": m.item.name, "qty": _plain(m.qty), "unit_name": _short(m.unit)}
        for m in mos
    ]  # fmt: skip
    data["made_pos"] = [
        {"id": o.pk, "number": o.number, "status_label": o.get_status_display(),
         "supplier_name": o.supplier.name, "line_count": o.lines.count()}
        for o in pos
    ]  # fmt: skip
    data["to_make_count"] = sum(1 for r in work["products"] if Decimal(r["to_make"]) > 0)
    data["to_buy_count"] = sum(
        1 for r in work["materials"] if r["state"] == "short" and r["source"] == "Purchased"
    )
    return data


# Saving --------------------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    bom = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)
    unit = serializers.IntegerField()
    due_date = serializers.DateField(required=False, allow_null=True)


class PlanSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    plan_date = serializers.DateField()
    branch = serializers.IntegerField()
    customer = serializers.IntegerField(required=False, allow_null=True)
    sales_order = serializers.IntegerField(required=False, allow_null=True)
    needed_by = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    use_free_stock = serializers.BooleanField(required=False, default=True)
    lines = LineSerializer(many=True, required=False, default=list)


def _save(p: ProductionPlan, data: dict) -> None:
    company = p.company
    from stock.transfers import _branch

    p.branch = _branch(company, data["branch"], "branch")
    p.name = data["name"].strip()
    if not p.name:
        raise ValidationError({"name": ["Give the plan a name."]})
    p.plan_date = data["plan_date"]
    p.customer = None
    if data.get("customer"):
        p.customer = Ledger.objects.filter(
            pk=data["customer"], company=company, party_side="customer"
        ).first()
        if p.customer is None:
            raise ValidationError({"customer": ["Pick a customer of this company."]})
    p.sales_order = None
    if data.get("sales_order"):
        p.sales_order = SalesOrder.objects.filter(pk=data["sales_order"], company=company).first()
        if p.sales_order is None:
            raise ValidationError({"sales_order": ["Pick a sales order of this company."]})
        p.customer = p.sales_order.customer
    p.needed_by = data.get("needed_by")
    p.notes = data.get("notes", "").strip()
    p.use_free_stock = data.get("use_free_stock", True)
    errors, rows = [], []
    for n, row in enumerate(data.get("lines") or [], start=1):
        item = Item.objects.filter(pk=row["item"], is_active=True).first()
        if item is None:
            errors.append(f"Line {n}: pick a product from the list.")
            continue
        choices = mfg.versions(item)
        if not choices:
            errors.append(f"Line {n}: {item.name} has no active BOM.")
            continue
        bom = choices[0]
        if row.get("bom"):
            bom = next((b for b in choices if b.pk == row["bom"]), None)
            if bom is None:
                errors.append(f"Line {n}: pick an active BOM version of {item.name}.")
                continue
        if not ItemUnit.objects.filter(item=item, unit=row["unit"]).exists():
            errors.append(f"Line {n}: pick one of the units of {item.name}.")
            continue
        if row["qty"] <= 0:
            errors.append(f"Line {n} ({item.name}): the quantity must be more than 0.")
            continue
        rows.append((item, bom, row))
    if errors:
        raise ValidationError({"lines": errors})
    if not p.number:
        p.number = numbering.next_document_number(company, KIND, p.plan_date, p.branch)
    p.save()
    p.lines.all().delete()
    ProductionPlanLine.objects.bulk_create(
        [
            ProductionPlanLine(
                plan=p,
                position=n,
                item=item,
                bom=bom,
                qty=row["qty"],
                unit_id=row["unit"],
                due_date=row.get("due_date"),
            )
            for n, (item, bom, row) in enumerate(rows, start=1)
        ]  # fmt: skip
    )


# Making the orders -----------------------------------------------------------------------


def make_mos(p: ProductionPlan, user, today=None) -> list[ManufacturingOrder]:
    """Draft manufacturing orders for what is to make, inner products first, each
    from its plan line's BOM version (the default for products inside others)."""
    today = today or timezone.localdate()
    if p.made.get("mos"):
        raise ValidationError({"detail": "Manufacturing orders were already made from this plan."})
    work = explode(p)
    due_of = {ln.item_id: ln.due_date for ln in p.lines.all()}
    made = []
    for row in reversed(work["products"]):
        qty = work["made"][row["item"]]
        if qty <= 0:
            continue
        item, bom = work["items"][row["item"]], work["boms"][row["item"]]
        due = due_of.get(item.pk) or p.needed_by or today
        due = max(due, today)
        rounded = planning.round_up(qty, None, _whole(item))
        data = {
            "branch": p.branch_id,
            "order_date": today,
            "item": item.pk,
            "qty": rounded,
            "unit": item.stock_unit_id,
            "bom": bom.pk,
            "start_date": today,
            "due_date": due,
            "sales_order": p.sales_order_id,
            "notes": f"Made from Production Plan {p.number} ({p.name}).",
            "mrp": item.mrp,
            "usp": item.usp,
            "usp_per": item.usp_per_id,
            "batch_no": item.batch_no,
            "best_before_value": item.best_before_value,
            "best_before_unit": item.best_before_unit,
            "packing_notes": bom.packing_notes,
            "cleaning_checklist": mfg.cleaning_for(p.company, bom),
            "added": [],
        }
        mo = ManufacturingOrder(company=p.company, created_by=user)
        mfg._save(mo, data)
        made.append(mo)
    if not made:
        raise ValidationError({"detail": "Nothing is to be made: free stock covers every product."})
    p.made = {**p.made, "mos": [m.pk for m in made]}
    p.save(update_fields=["made"])
    return made


def _whole(item: Item) -> bool:
    row = ItemUnit.objects.filter(item=item, unit=item.stock_unit_id).first()
    return row.whole_numbers if row is not None else True


def make_pos(p: ProductionPlan, user, today=None) -> tuple[list, list[str]]:
    """Draft purchase orders for the bought shortages, one per preferred supplier.
    Gives the orders and the materials left out (no supplier ledger)."""
    today = today or timezone.localdate()
    if p.made.get("pos"):
        raise ValidationError({"detail": "Purchase orders were already made from this plan."})
    short = [
        r for r in explode(p)["materials"] if r["state"] == "short" and r["source"] == "Purchased"
    ]
    if not short:
        raise ValidationError({"detail": "No bought material is short."})
    ledgers = planning.supplier_ledgers(p.company)
    items = {i.pk: i for i in Item.objects.filter(pk__in=[r["item"] for r in short])}
    factors = planning._factors(list(items))
    lines, left = [], []
    for r in short:
        item = items[r["item"]]
        ledger = ledgers.get(item.preferred_supplier_id) if item.preferred_supplier_id else None
        if ledger is None or not ledger.is_active:
            left.append(item.name)
            continue
        unit, qty, _whole_units = planning._in_purchase_unit(item, Decimal(r["shortage"]), factors)
        lines.append({"item": item, "unit": unit, "qty": qty, "supplier": ledger})
    made = []
    if lines:
        made = planning.make_orders(
            p.company, p.branch, lines, user, today,
            notes=f"Made from Production Plan {p.number} ({p.name}) for its shortages.",
            sales_order=p.sales_order,
        )  # fmt: skip
    if not made:
        raise ValidationError(
            {
                "detail": "No purchase order made: these have no Preferred Supplier ledger: "
                + ", ".join(left)
            }  # fmt: skip
        )
    p.made = {**p.made, "pos": [o.pk for o in made]}
    p.save(update_fields=["made"])
    return made, left


def load_lines(so: SalesOrder) -> list[dict]:
    """A sales order's lines for products we make, as plan lines."""
    rows = []
    for ln in so.lines.select_related("item", "unit").order_by("pk"):
        choices = mfg.versions(ln.item)
        if not choices:
            continue
        rows.append(
            {
                "item": ln.item_id,
                "item_name": ln.item.name,
                "bom": choices[0].pk,
                "qty": _plain(ln.qty),
                "unit": ln.unit_id,
                "due_date": so.delivery_date,
            }
        )
    return rows


# Views -------------------------------------------------------------------------------------


def _plans(company):
    return ProductionPlan.objects.filter(company=company).select_related(
        "company", "branch", "customer", "sales_order", "created_by"
    )


def _plan(request, pk: int) -> ProductionPlan:
    p = (
        ProductionPlan.objects.filter(pk=pk, company__in=visible_companies(request.user))
        .select_related("company", "branch", "customer", "sales_order", "created_by")
        .first()
    )
    if p is None or "production" not in p.company.modules:
        raise NotFound("No such production plan.")
    return p


SEARCHES = {
    "number": ["number"],
    "name": ["name"],
    "date": [paging.date_search("plan_date")],
    "branch": ["branch__name"],
    "customer": ["customer__name", "sales_order__number"],
}
SORTS = {"number": "number", "name": "name", "date": "plan_date", "branch": "branch__name"}


class ListView(APIView):
    """GET the company's plans (paged with ?page=); POST a new one."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        rows = _plans(company)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(Q(number__icontains=word) | Q(name__icontains=word))
        if "page" in request.query_params:
            return Response(
                paging.entry_page(
                    rows,
                    request.query_params,
                    lambda shown: [plan_out(p, report=False) for p in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=("-plan_date", "-pk"),
                )  # fmt: skip
            )
        return Response([plan_out(p, report=False) for p in rows[:500]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        p = ProductionPlan(company=company, created_by=request.user)
        _save(p, dict(serializer.validated_data))
        return Response(plan_out(_plan(request, p.pk)), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET the plan with its report, worked out again from stock as of now."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(plan_out(_plan(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        p = _plan(request, pk)
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _save(p, dict(serializer.validated_data))
        return Response(plan_out(_plan(request, p.pk)))

    @tenant_atomic()
    def delete(self, request, pk: int):
        _check(request, "create")
        p = _plan(request, pk)
        if p.made.get("mos") or p.made.get("pos"):
            raise ValidationError({"detail": "Orders were made from this plan; it is kept."})
        p.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MakeView(APIView):
    """POST {"what": "mos" | "pos"}: the draft orders from the plan."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        p = _plan(request, pk)
        what = request.data.get("what")
        left: list[str] = []
        if what == "mos":
            make_mos(p, request.user)
        elif what == "pos":
            _orders, left = make_pos(p, request.user)
        else:
            raise ValidationError({"what": ["Say mos or pos."]})
        data = plan_out(_plan(request, p.pk))
        data["left_out"] = left
        return Response(data)


class LoadView(APIView):
    """GET ?sales_order=ID: the order's products we make, as plan lines."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        so = SalesOrder.objects.filter(
            pk=request.query_params.get("sales_order") or 0, company=company
        ).first()
        if so is None:
            raise NotFound("No such sales order.")
        return Response(
            {"lines": load_lines(so), "customer": so.customer_id,
             "customer_name": so.customer.name, "delivery_date": so.delivery_date}
        )  # fmt: skip


class PdfView(APIView):
    """ "Material Requirement" (every material) or ?short=1 "Shortage List"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from core import printout

        _check(request, "view")
        p = _plan(request, pk)
        data = plan_out(p)
        short_only = request.query_params.get("short") == "1"
        mats = [m for m in data["materials"] if not short_only or Decimal(m["shortage"]) > 0]
        scope = " · ".join(
            x for x in [
                p.name, p.branch.name, p.plan_date.strftime("%d-%m-%Y"),
                data["customer_name"], data["sales_order_number"],
                p.needed_by and f"Needed by {p.needed_by.strftime('%d-%m-%Y')}",
            ] if x
        )  # fmt: skip
        sheets = [
            {"title": "Products To Make",
             "columns": ["Product", "Ordered", "Inside Others", "Total", "Free Stock",
                         "To Make", "Unit"],
             "rows": [[r["item_name"], r["ordered"], r["inside"], r["total"],
                       r["from_stock"], r["to_make"], r["unit_name"]]
                      for r in data["products"]]},
            {"title": "Shortage List" if short_only else "Materials Required",
             "columns": ["Material", "Source", "Needed", "In Stock", "Held", "Free",
                         "Coming In", "Shortage", "Unit", "Supplier"],
             "rows": [[m["item_name"], m["source"], m["needed"], m["in_stock"], m["held"],
                       m["free"], m["coming"], m["shortage"], m["unit_name"],
                       m["supplier_name"]] for m in mats]},
        ]  # fmt: skip
        title = "Shortage List" if short_only else "Material Requirement"
        response = printout.pdf_response(
            f"{title} {p.number}", scope, sheets, f"{p.number or KIND}-{title}"
        )
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response
