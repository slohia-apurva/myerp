from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse

from tenancy.context import use_tenant
from tenancy.models import Tenant


def tenant_slug_from_host(host: str, base_domain: str) -> str | None:
    """apurvam.myerp.in -> "apurvam"; myerp.in or a.b.myerp.in -> None."""
    host = host.split(":", 1)[0].lower()
    suffix = "." + base_domain.lower()
    if not host.endswith(suffix):
        return None
    slug = host[: -len(suffix)]
    if not slug or "." in slug:
        return None
    return slug


class TenantMiddleware:
    """Selects the tenant from the subdomain for the whole request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(settings.MYERP_TENANT_EXEMPT_PATHS):
            return self.get_response(request)

        slug = tenant_slug_from_host(request.get_host(), settings.MYERP_BASE_DOMAIN)
        tenant = None
        if not slug and (chosen := request.COOKIES.get(settings.MYERP_GROUP_COOKIE)):
            tenant = Tenant.objects.filter(slug=chosen).first()  # gone: the fallback serves
        slug = slug or settings.MYERP_FALLBACK_TENANT
        if tenant is None:
            tenant = Tenant.objects.filter(slug=slug).first() if slug else None
        if tenant is None:
            return JsonResponse({"detail": "Unknown or inactive tenant."}, status=404)
        if tenant.status != Tenant.Status.ACTIVE:
            # Suspended on the Owner Console: nobody signs in, the data stays.
            return JsonResponse(
                {"detail": "This MyERP account is suspended. Please contact MyERP."},
                status=403,
            )

        request.tenant = tenant
        with use_tenant(tenant):
            return self.get_response(request)


def choose_group(request, slug: str):
    """GET /api/group/<slug>/: open another group on an address without its
    own subdomain (staging has no domain yet, so every group shares one
    address; Sidharth, 2026-12-03: a second group for the migration trial).
    The choice is kept in a cookie; /api/group/default/ goes back to the
    address's own group. Signing in is still per group."""
    response = HttpResponseRedirect("/")
    if slug == "default":
        response.delete_cookie(settings.MYERP_GROUP_COOKIE)
        return response
    tenant = Tenant.objects.filter(slug=slug.lower()).first()
    if tenant is None:
        return JsonResponse({"detail": "No such group."}, status=404)
    response.set_cookie(
        settings.MYERP_GROUP_COOKIE,
        tenant.slug,
        max_age=365 * 24 * 3600,
        secure=request.is_secure(),
        httponly=True,
        samesite="Lax",
    )
    return response
