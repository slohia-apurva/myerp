"""A manufacturing order keeps files in the Attachments box (batch sheet,
QC report, photos)."""

from core import attachments


def _order(request, pk: int) -> attachments.Found:
    from manufacturing.orders import _order as find
    from manufacturing.orders import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such manufacturing order.")
    return attachments.Found(find(request, pk), may(request.user, "create"))


attachments.register("manufacturing_order", _order, "Manufacturing Order")


def _issue(request, pk: int) -> attachments.Found:
    from manufacturing.issues import _issue as find
    from manufacturing.issues import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such material issue.")
    return attachments.Found(find(request, pk), may(request.user, "create"))


def _return(request, pk: int) -> attachments.Found:
    from manufacturing.issues import _return as find
    from manufacturing.issues import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such material return.")
    return attachments.Found(find(request, pk), may(request.user, "create"))


attachments.register("material_issue", _issue, "Material Issue")
attachments.register("material_return", _return, "Material Return")


def _production(request, pk: int) -> attachments.Found:
    from manufacturing.issues import may
    from manufacturing.production import _entry as find

    if not may(request.user, "view"):
        raise attachments.NotFound("No such production entry.")
    return attachments.Found(find(request, pk), may(request.user, "create"))


attachments.register("production_entry", _production, "Production Entry")


def _plan(request, pk: int) -> attachments.Found:
    from manufacturing.issues import may
    from manufacturing.plans import _plan as find

    if not may(request.user, "view"):
        raise attachments.NotFound("No such production plan.")
    return attachments.Found(find(request, pk), may(request.user, "create"))


attachments.register("production_plan", _plan, "Production Plan")
