"""One bag number series for the whole tenant (Sidharth, 2026-12-05): every bag,
box or drum gets the next PK- number of the group, whichever company receives it,
and keeps that number wherever it goes, to another group company too, so a scan
or a search always finds the one bag. Numbers were per company before; both
series met at PK-000001."""

from django.db import connections
from django.db.models import Max

from tenancy.context import require_tenant

# A single 64-bit advisory key; Postgres keeps it apart from the (item, branch)
# pairs the posting engine locks.
LOCK_KEY = 0x5041434B  # "PACK"


def label(seq: int) -> str:
    return f"PK-{seq:06d}"


def last_used() -> int:
    """Hold the tenant's bag-number lock until the transaction ends and give the
    highest number given so far, in any company. Call inside tenant_atomic."""
    from core.models import Package

    with connections[require_tenant().db_alias].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_KEY])
    return Package.objects.aggregate(m=Max("seq"))["m"] or 0
