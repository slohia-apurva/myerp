"""When a fixed asset counts as in use (core.locks): once a bill names it."""

from core import locks


def _bills(asset) -> str:
    from buying.models import PurchaseInvoice

    return locks._count(
        PurchaseInvoice.objects.filter(expense_lines__asset=asset)
        .exclude(status=PurchaseInvoice.CANCELLED)
        .distinct(),
        "purchase bill",
    )


locks.register("fixed_asset", _bills)
