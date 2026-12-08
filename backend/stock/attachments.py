"""Stock entries keep files in the Attachments box (the e-way bill, the
transporter's receipt, the customer's challan)."""

from core import attachments


def _stock_transfer(request, pk: int) -> attachments.Found:
    from stock.transfers import _transfer, may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such stock transfer.")
    return attachments.Found(_transfer(request, pk), may(request.user, "create"))


attachments.register("stock_transfer", _stock_transfer, "Stock Transfer")


def _customer_stock(kind: str):
    def find(request, pk: int) -> attachments.Found:
        from stock.customer import _entry
        from stock.transfers import may

        if not may(request.user, "view"):
            raise attachments.NotFound("No such stock entry.")
        e = _entry(request, pk)
        if e.kind != kind:
            raise attachments.NotFound("No such stock entry.")
        return attachments.Found(e, may(request.user, "create"))

    return find


# A customer's challan, a photo of the goods as they came.
attachments.register("stock_receipt", _customer_stock("receipt"), "Stock Receipt")
attachments.register("stock_delivery", _customer_stock("delivery"), "Stock Delivery")


def _own_use(request, pk: int) -> attachments.Found:
    from stock.own_use import _entry
    from stock.transfers import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such own use entry.")
    return attachments.Found(_entry(request, pk), may(request.user, "create"))


attachments.register("own_use", _own_use, "Own Use")


def _opening_stock(request, pk: int) -> attachments.Found:
    from stock.opening import _entry
    from stock.transfers import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such opening stock entry.")
    return attachments.Found(_entry(request, pk), request.user.is_owner)


# The count sheets the opening stock came from.
attachments.register("opening_stock", _opening_stock, "Opening Stock")


def _stock_adjustment(request, pk: int) -> attachments.Found:
    from stock.adjustment import _entry
    from stock.transfers import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such stock adjustment.")
    return attachments.Found(_entry(request, pk), request.user.is_owner)


# The signed count sheet behind the adjustment.
attachments.register("stock_adjustment", _stock_adjustment, "Stock Adjustment")
