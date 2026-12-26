import re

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


GROUP_PATH = re.compile(r"^/g/([a-z0-9][a-z0-9-]*)(/.*)?$")


def group_session_cookie(slug: str) -> str:
    """The sign-in cookie of a group opened at /g/<slug>/: each group keeps
    its own, so signing in to one group never signs another tab out."""
    return f"{settings.SESSION_COOKIE_NAME}_{slug}"


class GroupPathMiddleware:
    """Opens a group at /g/<slug>/ on an address shared by several groups
    (staging has no domain yet). The group sits in the page's own address, so
    every tab keeps the group it was opened on (Sidharth, 2026-12-26: two
    groups side by side; a cookie made every tab follow the last one opened).

    /g/<slug>/api/... is served as /api/... for that group, /g/<slug>/ as the
    app itself. Placed above WhiteNoise, which serves the app by path_info."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        match = GROUP_PATH.match(request.path_info)
        if not match:
            return self.get_response(request)
        slug, rest = match.group(1), match.group(2)
        if rest is None:  # /g/beta: the app's own relative links need the slash
            return HttpResponseRedirect(f"/g/{slug}/")
        request.path_info = rest
        request.group_slug = slug
        own, name = group_session_cookie(slug), settings.SESSION_COOKIE_NAME
        cookies = {k: v for k, v in request.COOKIES.items() if k != name}
        if own in cookies:
            cookies[name] = cookies.pop(own)
        request.COOKIES = cookies
        response = self.get_response(request)
        if name in response.cookies:  # signed in, out, or the session renewed
            morsel = response.cookies.pop(name)
            response.cookies[own] = morsel.value
            for key, value in morsel.items():
                if value:
                    response.cookies[own][key] = value
        return response


class TenantMiddleware:
    """Selects the tenant for the whole request: from the subdomain, else from
    /g/<slug>/ (GroupPathMiddleware), else the address's fallback group."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info.startswith(settings.MYERP_TENANT_EXEMPT_PATHS):
            return self.get_response(request)

        slug = tenant_slug_from_host(request.get_host(), settings.MYERP_BASE_DOMAIN)
        tenant = None
        if not slug and (chosen := getattr(request, "group_slug", None)):
            tenant = Tenant.objects.filter(slug=chosen).first()
            if tenant is None:
                return JsonResponse({"detail": "No such group."}, status=404)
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
    Sends the tab to /g/<slug>/ (GroupPathMiddleware); /api/group/default/
    goes back to the address's own group. Also clears the cookie that used to
    hold the choice for every tab."""
    if slug == "default":
        response = HttpResponseRedirect("/")
    else:
        tenant = Tenant.objects.filter(slug=slug.lower()).first()
        if tenant is None:
            return JsonResponse({"detail": "No such group."}, status=404)
        response = HttpResponseRedirect(f"/g/{tenant.slug}/")
    response.delete_cookie(settings.MYERP_GROUP_COOKIE)
    return response
