"""Price lists (Sidharth, 2026-11-14): named sets of rates, for selling or for
buying, each rate starting on a date, with lower rates for bigger quantities.

A customer picks a Selling list (Party.price_list) and may have rates of its
own for single items (PartyItemPrice, edited from the customer and from the
item; one set of data seen from both sides). Where the customer has any rate
for an item, only those are used for it; otherwise its price list, and
otherwise nothing (the item's own MRP is unchanged). Sales and purchase
documents call `rate_for` when they are built.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from core import duplicates, exchange
from core.api import EDIT, VIEW, Signed, _check
from core.locks import refuse_key_changes
from core.models import Currency, Item, Party, PartyItemPrice, PriceList, PriceListLine, Unit
from tenancy.context import tenant_atomic

LINE_FIELDS = [
    "id", "item", "item_name", "unit", "unit_label", "min_qty", "rate", "from_date", "valid_upto",
]  # fmt: skip


def unit_label(unit: Unit) -> str:
    return f"{unit.name} ({unit.short_name})"


class LineSerializer(serializers.ModelSerializer):
    item = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all())
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all())
    item_name = serializers.CharField(source="item.name", read_only=True)
    unit_label = serializers.SerializerMethodField()

    def get_unit_label(self, line) -> str:
        return unit_label(line.unit)

    class Meta:
        model = PriceListLine
        fields = LINE_FIELDS
        read_only_fields = ["id"]
        extra_kwargs = {"min_qty": {"required": False}, "valid_upto": {"required": False}}


def clean_lines(rows: list[dict], who: str) -> list[dict]:
    """Check a set of price lines: the unit is one the item has, the quantity
    and rate make sense, and no line repeats."""
    seen: set[tuple] = set()
    out = []
    unit_ids: dict[int, set[int]] = {}
    for row in rows:
        item, unit = row["item"], row["unit"]
        qty = row.get("min_qty") if row.get("min_qty") is not None else Decimal(1)
        if qty <= 0:
            raise ValidationError({who: [f"{item.name}: From Qty must be more than 0."]})
        if item.pk not in unit_ids:
            unit_ids[item.pk] = set(item.units.values_list("unit_id", flat=True))
        if unit.pk not in unit_ids[item.pk]:
            raise ValidationError(
                {who: [f"{item.name} is not kept in {unit_label(unit)}; pick one of its units."]}
            )
        upto = row.get("valid_upto")
        if upto is not None and upto < row["from_date"]:
            raise ValidationError({who: [f"{item.name}: Valid Upto cannot be before From Date."]})
        who_for = row["party"].pk if row.get("party") else None
        key = (who_for, item.pk, unit.pk, qty, row["from_date"])
        if key in seen:
            raise ValidationError(
                {
                    who: [
                        f"{item.name} ({unit_label(unit)}) has two prices for the same "
                        f"quantity and date."
                    ]
                }
            )
        seen.add(key)
        out.append({**row, "min_qty": qty})
    return out


# Price lists ---------------------------------------------------------------


class PriceListSerializer(serializers.ModelSerializer):
    lines = LineSerializer(many=True, required=False)
    currency = serializers.SlugRelatedField(
        slug_field="code", queryset=Currency.objects.all(), allow_null=True, required=False
    )
    price_count = serializers.SerializerMethodField()
    party_count = serializers.IntegerField(read_only=True, default=0)  # customers and suppliers
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    lock = serializers.SerializerMethodField()

    class Meta:
        model = PriceList
        fields = [
            "id", "name", "kind", "kind_label", "currency", "is_active", "notes",
            "lines", "price_count", "party_count", "lock",
        ]  # fmt: skip

    def get_price_count(self, plist) -> int:
        return plist.lines.count()

    def get_lock(self, plist) -> dict | None:
        if self.context.get("list"):  # an export: no per-record "in use" checks
            return None
        from core.locks import lock_status

        return lock_status("price_list", plist)


def _save_list(plist: PriceList, data: dict) -> PriceList:
    lines = data.pop("lines", None)
    if "name" in data:
        data["name"] = duplicates.tidy(data["name"])
        duplicates.check_name(
            PriceList.objects.all(),
            data["name"],
            exclude=plist.pk,
            kind="price_list",
            message='There is already a price list named "{name}".',
        )
    refuse_key_changes("price_list", plist, data)
    for field in ("name", "kind", "currency", "is_active", "notes"):
        if field in data:
            setattr(plist, field, data[field])
    try:
        plist.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    if lines is not None:
        lines = clean_lines(lines, "lines")
    plist.save()
    if lines is not None:
        plist.lines.all().delete()
        PriceListLine.objects.bulk_create(
            [
                PriceListLine(
                    price_list=plist,
                    item=r["item"],
                    unit=r["unit"],
                    min_qty=r["min_qty"],
                    rate=r["rate"],
                    from_date=r["from_date"],
                    valid_upto=r.get("valid_upto"),
                )
                for r in lines
            ]
        )
        recorder.touch(plist)
    return plist


def _count_parties(request=None):
    return PriceList.objects.annotate(
        party_count=Count("parties", distinct=True) + Count("suppliers", distinct=True)
    )


exchange.register(
    exchange.Master(
        key="price-lists",
        label="Price lists",
        noun="price list",
        serializer=PriceListSerializer,
        queryset=lambda ctx: PriceList.objects.prefetch_related(
            "lines__item", "lines__unit"
        ).order_by("name"),
        save=lambda ctx, plist, data: _save_list(plist or PriceList(), data),
        exclude=("price_count", "party_count", "kind_label", "lock"),
        labels={
            "kind": "Type",
            "lines": "Prices",
            "lines.item": "Item",
            "lines.unit": "Unit",
            "lines.min_qty": "From qty",
            "lines.rate": "Rate",
            "lines.from_date": "From date",
            "lines.valid_upto": "Valid upto",
        },
        hints={"lines.rate": "Before GST"},
    )
)


class PriceListListView(APIView):
    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        rows = _count_parties().prefetch_related("lines__item", "lines__unit").order_by("name")
        return Response(PriceListSerializer(rows, many=True).data)

    @tenant_atomic()
    def post(self, request):
        _check(request, EDIT)
        serializer = PriceListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plist = PriceList()
        _save_list(plist, dict(serializer.validated_data))
        return Response(PriceListSerializer(plist).data, status=status.HTTP_201_CREATED)


class PriceListDetailView(APIView):
    """Edit only: price lists are never deleted, only disabled."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, EDIT)
        plist = PriceList.objects.select_for_update().filter(pk=pk).first()
        if plist is None:
            raise NotFound("No such price list.")
        serializer = PriceListSerializer(plist, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _save_list(plist, dict(serializer.validated_data))
        return Response(PriceListSerializer(plist).data)


# A customer's own prices, from the customer and from the item ---------------


class PartyPriceSerializer(LineSerializer):
    party = serializers.PrimaryKeyRelatedField(queryset=Party.objects.all())
    side = serializers.ChoiceField(choices=PriceList.KINDS, required=False)
    party_name = serializers.CharField(source="party.name", read_only=True)

    class Meta:
        model = PartyItemPrice
        fields = [*LINE_FIELDS, "party", "party_name", "side"]
        validators = []  # a set is replaced as a whole; clean_lines refuses repeats
        read_only_fields = ["id"]
        extra_kwargs = {"min_qty": {"required": False}, "valid_upto": {"required": False}}


def _replace_party_prices(qs, rows: list[dict], who: str, side: str) -> None:
    rows = clean_lines(rows, who)
    qs.filter(side=side).delete()
    PartyItemPrice.objects.bulk_create(
        [
            PartyItemPrice(
                side=side,
                party=r["party"],
                item=r["item"],
                unit=r["unit"],
                min_qty=r["min_qty"],
                rate=r["rate"],
                from_date=r["from_date"],
                valid_upto=r.get("valid_upto"),
            )
            for r in rows
        ]
    )


def _side(request) -> str:
    """ "selling" (customers) unless ?side=buying (suppliers)."""
    side = request.query_params.get("side", PriceList.SELLING)
    if side not in (PriceList.SELLING, PriceList.BUYING):
        raise ValidationError({"side": ["Use selling or buying."]})
    return side


def _refuse_items_not_dealt(party: Party, side: str, rows) -> None:
    """A party's own price is only for an item it may deal in: with products listed
    on its form, those and items ticked "Offer to all" (Sidharth 2026-11-25). Prices
    it already has stay, so a shorter product list does not block the save."""
    from core.parties import items_for_party

    allowed = set(
        items_for_party(party, "customer" if side == PriceList.SELLING else "supplier").values_list(
            "pk", flat=True
        )
    )
    allowed |= set(
        PartyItemPrice.objects.filter(party=party, side=side).values_list("item_id", flat=True)
    )
    bad = sorted({r["item"].name for r in rows if r["item"].pk not in allowed})
    if bad:
        who = "customer" if side == PriceList.SELLING else "supplier"
        raise ValidationError(
            {
                "prices": [
                    f"{name} is not one of this {who}'s products. Add it on the "
                    '"Products" tab first, or tick "Offer to all" on the item.'
                    for name in bad
                ]
            }
        )


class PartyPricesView(APIView):
    """GET or PUT one customer's (or, with ?side=buying, supplier's) own prices; PUT
    replaces the set."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        qs = PartyItemPrice.objects.filter(party_id=pk, side=_side(request))
        return Response(
            PartyPriceSerializer(qs.select_related("item", "unit", "party"), many=True).data
        )

    @tenant_atomic()
    def put(self, request, pk: int):
        _check(request, EDIT)
        party = Party.objects.select_for_update().filter(pk=pk).first()
        if party is None:
            raise NotFound("No such customer or supplier.")
        rows = [{**r, "party": party.pk} for r in (request.data or [])]
        serializer = PartyPriceSerializer(data=rows, many=True)
        serializer.is_valid(raise_exception=True)
        side = _side(request)
        _refuse_items_not_dealt(party, side, serializer.validated_data)
        _replace_party_prices(
            PartyItemPrice.objects.filter(party=party), serializer.validated_data, "prices", side
        )
        qs = PartyItemPrice.objects.filter(party=party, side=side)
        return Response(
            PartyPriceSerializer(qs.select_related("item", "unit", "party"), many=True).data
        )


class ItemPricesView(APIView):
    """GET or PUT the prices customers (side=selling) or suppliers (side=buying) have for
    one item."""

    permission_classes = [Signed]
    side = PriceList.SELLING

    def get(self, request, pk: int):
        _check(request, VIEW)
        qs = PartyItemPrice.objects.filter(item_id=pk, side=self.side)
        qs = qs.select_related("item", "unit", "party")
        return Response(PartyPriceSerializer(qs.order_by("party__name"), many=True).data)

    @tenant_atomic()
    def put(self, request, pk: int):
        _check(request, EDIT)
        item = Item.objects.select_for_update().filter(pk=pk).first()
        if item is None:
            raise NotFound("No such item.")
        rows = [{**r, "item": item.pk} for r in (request.data or [])]
        serializer = PartyPriceSerializer(data=rows, many=True)
        serializer.is_valid(raise_exception=True)
        _replace_party_prices(
            PartyItemPrice.objects.filter(item=item), serializer.validated_data, "prices", self.side
        )
        qs = PartyItemPrice.objects.filter(item=item, side=self.side)
        qs = qs.select_related("item", "unit", "party")
        return Response(PartyPriceSerializer(qs.order_by("party__name"), many=True).data)


class ItemSupplierPricesView(ItemPricesView):
    """The same for suppliers' prices of one item."""

    side = PriceList.BUYING


# Finding a rate (used by sales and purchase documents when they are built) ---


def _in_force(lines, qty: Decimal, on: datetime.date):
    """The latest-started rate of the biggest From Qty slab not above qty."""
    started = [ln for ln in lines if ln.from_date <= on and ln.min_qty <= qty]
    if not started:
        return None
    biggest = max(ln.min_qty for ln in started)
    return max((ln for ln in started if ln.min_qty == biggest), key=lambda ln: ln.from_date)


def rate_for(
    party: Party | None,
    item: Item,
    unit: Unit,
    qty,
    on: datetime.date,
    side: str = PriceList.SELLING,
) -> Decimal | None:
    """The rate for `qty` of `item` in `unit` on a date: the customer's (side
    "selling") or supplier's (side "buying") own prices for the item once one
    has started (if none fits the quantity, no rate), otherwise its price list,
    otherwise None."""
    return find_rate(party, item, unit, qty, on, side)[0]


def find_rate(
    party: Party | None,
    item: Item,
    unit: Unit,
    qty,
    on: datetime.date,
    side: str = PriceList.SELLING,
) -> tuple[Decimal | None, str]:
    """`rate_for` with where the rate came from, for the screen to say: "own"
    (the party's own Item Prices), the price list's name, or "" (no rate). An
    expired price gives 0 (see `find_price`)."""
    found = find_price(party, item, unit, qty, on, side)
    return found.rate, found.source


@dataclass(frozen=True)
class Price:
    """A rate found for an order line. `expired` is the price's Valid Upto when
    that day is before the order date (Sidharth, 2026-12-08): the rate is then 0
    and never falls back to another price; `valid_upto` is its end in any case."""

    rate: Decimal | None = None
    source: str = ""
    valid_upto: datetime.date | None = None
    expired: datetime.date | None = None
    list_id: int | None = None  # the price list it came from, if any


def _price(line, source: str, on: datetime.date) -> Price:
    list_id = getattr(line, "price_list_id", None)
    if line.valid_upto is not None and line.valid_upto < on:
        return Price(Decimal("0"), source, line.valid_upto, line.valid_upto, list_id)
    return Price(line.rate, source, line.valid_upto, None, list_id)


def find_price(
    party: Party | None,
    item: Item,
    unit: Unit,
    qty,
    on: datetime.date,
    side: str = PriceList.SELLING,
) -> Price:
    """The party's own price for the item once one has started (if none fits the
    quantity, no rate), otherwise its price list, otherwise none. The line in
    force is the latest started one; if its Valid Upto has passed the rate is 0."""
    qty = Decimal(qty)
    list_id = None
    if party is not None:
        list_id = party.price_list_id if side == PriceList.SELLING else party.buying_price_list_id
        own = list(PartyItemPrice.objects.filter(party=party, side=side, item=item, unit=unit))
        if own:
            line = _in_force(own, qty, on)
            if line is not None:
                return _price(line, "own", on)
            if any(ln.from_date <= on for ln in own):
                return Price()
    if list_id:
        theirs = PriceListLine.objects.filter(price_list_id=list_id, item=item, unit=unit)
        line = _in_force(list(theirs.select_related("price_list")), qty, on)
        if line is not None:
            return _price(line, line.price_list.name, on)
    return Price()


# Locked rates (Sidharth, 2026-11-26) ----------------------------------------
# A rate that comes from the party's own Item Prices or its price list cannot be
# typed over on an order; only a line with no such price takes a typed rate.
# Later documents (receipts, delivery notes, invoices, returns) copy the order's
# rate, so the lock holds all the way down. The Purchase Invoice's Bill Rate
# stays open to match the supplier's bill; a bill above a locked rate tells
# the purchaser (buying.invoices.tell_rate_differences).

TYPED = "Typed"


def source_words(source: str, side: str = PriceList.SELLING, price: Price | None = None) -> str:
    """How the screens name where a rate came from ("own", a list's name, or ""),
    with its end date when it has one."""
    if source == "own":
        words = "Customer's price" if side == PriceList.SELLING else "Supplier's own price"
    else:
        words = f"Price list: {source}" if source else ""
    if words and price is not None and price.expired is not None:
        words += f" · price expired {price.expired:%d-%m-%Y}"
    elif words and price is not None and price.valid_upto is not None:
        words += f" · valid upto {price.valid_upto:%d-%m-%Y}"
    return words


def is_locked(rate_source: str) -> bool:
    """Whether a stored line source (source_words, or TYPED) names a master price."""
    return bool(rate_source) and rate_source != TYPED and not rate_source.startswith("MRP")


def check_rate(
    party: Party | None,
    item: Item,
    unit: Unit,
    qty,
    on: datetime.date,
    side: str,
    rate: Decimal,
    discount: Decimal = Decimal("0"),
) -> tuple[str, str]:
    """(the line's rate source to keep, a problem or ""). A line whose item has a
    price for this party must carry exactly that rate, with no discount."""
    if party is None:
        return TYPED, ""
    price = find_price(party, item, unit, qty, on, side)
    found, source = price.rate, price.source
    if found is None:
        return TYPED, ""
    words = source_words(source, side, price)
    who = "customer" if side == PriceList.SELLING else "supplier"
    from_where = f'price list "{source}"' if source != "own" else f"the {who}'s own price"
    if price.expired is not None and Decimal(rate) != found:
        return words, (
            f"the price of {item.name} in {from_where} expired on {price.expired:%d-%m-%Y}, "
            "so its rate is 0 until a new price is added."
        )
    if Decimal(rate) != found:
        return words, (
            f"the rate of {item.name} is set by {from_where} at {found.normalize():f} "
            "and cannot be changed here."
        )
    if discount:
        return words, f"{item.name} has its rate from {from_where}, so it takes no discount."
    return words, ""


def expired_problem(
    party: Party | None, item: Item, unit: Unit, qty, on: datetime.date, side: str
) -> tuple[str, Price]:
    """Why a line cannot be submitted because its price has expired, or ""
    (Sidharth, 2026-12-08: rate 0 is kept on the draft, Submit stops)."""
    if party is None:
        return "", Price()
    price = find_price(party, item, unit, qty, on, side)
    if price.expired is None:
        return "", price
    who = "customer" if side == PriceList.SELLING else "supplier"
    where = f'price list "{price.source}"' if price.source != "own" else f"the {who}'s own prices"
    return (
        f"the price of {item.name} in {where} expired on {price.expired:%d-%m-%Y}. "
        "Add a new price, then come back to this order: its rate is read again."
    ), price


def refuse_expired(party: Party | None, lines, on: datetime.date, side: str, ledger=None) -> None:
    """Stop a Submit while any order line has an expired price, as "Line n: …",
    linking to the price list (or the party's ledger, for its own prices)."""
    problems, lines_out, link = [], [], None
    for n, ln in enumerate(lines, start=1):
        problem, price = expired_problem(party, ln.item, ln.unit, ln.qty, on, side)
        if not problem:
            continue
        problems.append(f"Line {n}: {problem[0].upper()}{problem[1:]}")
        lines_out.append({"line": n, "text": f"{problem[0].upper()}{problem[1:]}"})
        if link is None and price.list_id:
            link = {
                "kind": "price_list",
                "id": price.list_id,
                "name": price.source,
                "new_tab": True,
            }
        elif link is None and ledger is not None:
            link = {
                "kind": "ledger",
                "id": ledger.pk,
                "name": ledger.name,
                "company": ledger.company_id,
                "new_tab": True,
            }
    if problems:
        # "expired_prices" lets the order screens show the popup with "Go to line".
        raise ValidationError(
            {
                "lines": problems,
                "expired_prices": lines_out,
                **({"existing": link} if link else {}),
            }
        )
