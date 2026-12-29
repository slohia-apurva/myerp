"""One page of 25 of a long master list (Sidharth, 2026-11-24: "max 25 rows per
page", column searches on the server, inactive records hidden behind "Show
Inactive", click a heading to sort). The Items screen came first (core/items.py);
other lists use this.

A list's GET with ?page=N answers {count, page, pages, page_size, results}:
* each column search box sends its text under the column's search name, and
  every word typed must appear in one of that column's fields;
* inactive rows are left out unless ?inactive=1, and then sit in A to Z order with
  the active ones (Sidharth, 2026-12-29), the screen marking them inactive;
* ?sort=key sorts A to Z by that column, ?sort=-key Z to A, empty values last.
"""

from __future__ import annotations

from collections.abc import Callable

from django.db.models import CharField, F, Q, QuerySet, Sum
from django.db.models.functions import Cast
from django.db.models.lookups import Contains

PAGE_SIZE = 25


def words(text: str) -> list[str]:
    return [w for w in text.replace("%", " ").split() if w]


Finder = str | Callable[[str], Q]


def search(rows: QuerySet, params, columns: dict[str, list[Finder]]) -> QuerySet:
    """`columns` maps a search name to the fields it looks in; a field may also be a
    function from the word typed to a filter (`date_search`, `amount_search`, ...)."""
    for name, fields in columns.items():
        for word in words(params.get(name, "")):
            match = Q()
            for field in fields:
                match |= field(word) if callable(field) else Q(**{f"{field}__icontains": word})
            rows = rows.filter(match)
    return rows


def one_page(
    rows: QuerySet,
    params,
    serialize: Callable[[QuerySet], list],
    *,
    sorts: dict[str, str],
    then: tuple[str, ...] = ("name", "pk"),
) -> dict:
    if params.get("inactive") != "1":
        rows = rows.filter(is_active=True)
    key = params.get("sort", "")
    field = sorts.get(key.removeprefix("-"))
    by = []
    if field:
        expr = F(field)
        by = [expr.desc(nulls_last=True) if key.startswith("-") else expr.asc(nulls_last=True)]
    rows = rows.order_by(*by, *then)
    count = rows.count()
    last = max(1, -(-count // PAGE_SIZE))
    try:
        page = min(max(1, int(params.get("page", 1))), last)
    except ValueError:
        page = 1
    return {
        "count": count,
        "page": page,
        "pages": last,
        "page_size": PAGE_SIZE,
        "results": serialize(rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]),
    }


PICK_LIMIT = 50


def picked(rows: QuerySet, params, fields: list[str]) -> QuerySet:
    """For a type-to-search picker on an entry form (Sidharth 2026-11-24: big
    masters load as the person types). ?q= gives the first 50 active rows by name
    whose `fields` hold every word typed (an empty q gives the first 50), and
    ?ids= adds the rows the form already has, active or not."""
    ids = {int(x) for x in params.get("ids", "").split(",") if x.strip().isdigit()}
    if "q" not in params:
        return rows.filter(pk__in=ids)
    found = search(rows.filter(is_active=True), {"q": params.get("q", "")}, {"q": fields})
    first = found.order_by("name", "pk").values_list("pk", flat=True)[:PICK_LIMIT]
    return rows.filter(pk__in=set(first) | ids)


def lean_setup(params) -> bool:
    """An entry form's setup asked with ?search=1 leaves out the big master lists
    that the form's pickers fetch as the person types."""
    return params.get("search") == "1"


# Entry lists ---------------------------------------------------------------------
# Purchase orders, receipts, invoices and the other entry lists page on the server too
# (Sidharth, 2026-11-30: "make sure these listing screens load faster"). Their column
# searches match what the screen shows: dates as 25-08-2026 or "Aug 2026", amounts as
# typed, a status by its label.

ALL_LIMIT = 5000  # ?page=all: every row, for Print and Download PDF

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
NOTHING = Q(pk__in=[])


def draft_number(word: str) -> Q:
    """A draft has no number yet and the lists show "Draft" for it."""
    return Q(number="") if "draft".startswith(word.lower()) else NOTHING


def empty_as(label: str, field: str) -> Callable[[str], Q]:
    """A column that shows `label` when `field` is empty ("By Customer" for no
    transporter)."""

    def match(word: str) -> Q:
        return Q(**{f"{field}__isnull": True}) if word.lower() in label.lower() else NOTHING

    return match


def count_search(field: str) -> Callable[[str], Q]:
    """A count column (annotated as `field`): the number typed."""

    def match(word: str) -> Q:
        return Q(**{field: int(word)}) if word.isdigit() else NOTHING

    return match


def date_search(field: str) -> Callable[[str], Q]:
    """A date column's search box: "25-08-2026", "25-08", "08-2026", "2026", "aug" or "25"
    (as the list shows "25-08-2026"), or "25 Aug 2026" word by word."""

    def match(word: str) -> Q:
        w = word.strip().lower().replace("/", "-").replace(".", "-")
        parts = w.split("-")
        if all(p.isdigit() for p in parts) and len(parts) <= 3:
            nums = [int(p) for p in parts]
            if len(parts) == 3:
                d, m, y = nums
                return Q(**{f"{field}__day": d, f"{field}__month": m, f"{field}__year": y})
            if len(parts) == 2:
                a, b = nums
                if len(parts[1]) == 4:  # 08-2026
                    return Q(**{f"{field}__month": a, f"{field}__year": b})
                return Q(**{f"{field}__day": a, f"{field}__month": b})
            (n,) = nums
            if len(parts[0]) == 4:
                return Q(**{f"{field}__year": n})
            return Q(**{f"{field}__day": n}) | Q(**{f"{field}__month": n})
        for i, m in enumerate(MONTHS, start=1):
            if len(w) >= 3 and m.startswith(w[:3]) and w.isalpha():
                return Q(**{f"{field}__month": i})
        return NOTHING

    return match


def amount_search(field: str) -> Callable[[str], Q]:
    """An amount column: "24,80,625" or "2480625.5" finds 24,80,625.50."""

    def match(word: str) -> Q:
        w = word.replace(",", "").replace("₹", "").strip()
        if not w or not all(ch.isdigit() or ch == "." for ch in w):
            return NOTHING
        return Q(Contains(Cast(field, CharField()), w))

    return match


def choice_search(field: str, choices: list[tuple[str, str]]) -> Callable[[str], Q]:
    """A status column: the word typed is looked for in the labels the list shows."""

    def match(word: str) -> Q:
        w = word.lower()
        values = [v for v, label in choices if w in label.lower()]
        return Q(**{f"{field}__in": values}) if values else NOTHING

    return match


def entry_page(
    rows: QuerySet,
    params,
    serialize: Callable[[QuerySet], list],
    *,
    searches: dict[str, list[Finder]],
    sorts: dict[str, str],
    then: tuple[str, ...],
    totals: dict[str, str] | None = None,
    more_totals: Callable[[QuerySet], dict] | None = None,
    searched_many: bool = False,
) -> dict:
    """One page of 25 of an entry list: {count, page, pages, page_size, results, totals}.
    Like `one_page` but with no inactive rows to hide, newest first unless a heading is
    clicked (?sort=key / -key), and `totals` (column key -> amount field) added up over
    every row found, not just the page. ?page=all gives every row (up to ALL_LIMIT),
    for Print and Download PDF. `more_totals` adds sums worked out in Python (over the
    rows found); `searched_many`: a search goes through a list, so rows are made
    distinct."""
    rows = search(rows, params, searches)
    key = params.get("sort", "")
    field = sorts.get(key.removeprefix("-"))
    by = []
    if field:
        # A field written "-name" sorts the other way round ("Days Waiting" by the date).
        down = key.startswith("-") != field.startswith("-")
        expr = F(field.removeprefix("-"))
        by = [expr.desc(nulls_last=True) if down else expr.asc(nulls_last=True)]
    rows = rows.order_by(*by, *then)
    if searched_many:
        rows = rows.distinct()
    count = rows.count()
    # Summed over each entry once, though a search through a list (its orders, its
    # lines) can meet one entry more than once.
    once = rows.model.objects.filter(pk__in=rows.order_by().values("pk"))
    sums = once.aggregate(**{k: Sum(f) for k, f in (totals or {}).items()})
    out_totals = {k: str(v or 0) for k, v in sums.items()}
    if more_totals:
        out_totals.update({k: str(v) for k, v in more_totals(once).items()})
    if params.get("page") == "all":
        shown = serialize(rows[:ALL_LIMIT])
        return {"count": count, "page": 1, "pages": 1, "page_size": len(shown),
                "results": shown, "totals": out_totals}  # fmt: skip
    last = max(1, -(-count // PAGE_SIZE))
    try:
        page = min(max(1, int(params.get("page", 1))), last)
    except ValueError:
        page = 1
    return {
        "count": count,
        "page": page,
        "pages": last,
        "page_size": PAGE_SIZE,
        "results": serialize(rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]),
        "totals": out_totals,
    }
