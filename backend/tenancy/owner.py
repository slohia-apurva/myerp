"""Owner Console sign-in: the MyERP software owner, outside every customer.

The software owner (the people whose Google sign-in emails are in
MYERP_PLATFORM_ADMINS, the "platform-admins" secret) signs in at #/owner and
is NOT a user inside any customer (Sidharth, 2026-12-01). Users and their
sign-in sessions live in each customer's own database, so the owner's sign-in
is a signed cookie of its own instead: it holds the email, lasts as long as a
customer's session, and is checked against the list on every request, so
taking an email off the list ends that sign-in at once.

These endpoints (and the Central ones in core/central.py) are in
MYERP_TENANT_EXEMPT_PATHS: they work on an address that has no customer yet,
which is how a fresh production starts.
"""

from dataclasses import dataclass

from django.conf import settings
from django.core import signing
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

COOKIE = "myerp_owner"
SALT = "myerp.owner-console"
FAILED = "Google sign-in did not work. Please try again."
NOT_SET_UP = "Google sign-in is not set up for this address yet."


def owner_emails() -> set[str]:
    return {e.strip().lower() for e in settings.MYERP_PLATFORM_ADMINS.split(",") if e.strip()}


@dataclass(frozen=True)
class SoftwareOwner:
    """Who is signed in to the Owner Console. Not a customer's user."""

    email: str
    is_authenticated: bool = True
    is_anonymous: bool = False


def make_cookie(email: str) -> str:
    return signing.dumps({"e": email.strip().lower()}, salt=SALT)


def owner_from_cookie(request) -> SoftwareOwner | None:
    value = request.COOKIES.get(COOKIE)
    if not value:
        return None
    try:
        data = signing.loads(value, salt=SALT, max_age=settings.SESSION_COOKIE_AGE)
    except signing.BadSignature:
        return None
    email = str(data.get("e", "")).lower()
    return SoftwareOwner(email) if email and email in owner_emails() else None


class _CsrfCheck(CsrfViewMiddleware):
    def _reject(self, request, reason):
        return reason


class OwnerAuthentication(BaseAuthentication):
    """Reads the Owner Console cookie (never a customer's session) and, like a
    session, asks for the CSRF token on every change."""

    def authenticate(self, request):
        owner = owner_from_cookie(request)
        if owner is None:
            return None
        check = _CsrfCheck(lambda r: None)
        check.process_request(request._request)
        reason = check.process_view(request._request, None, (), {})
        if reason:
            raise PermissionDenied(f"CSRF failed: {reason}")
        return owner, None


class IsSoftwareOwner(BasePermission):
    message = "Only the MyERP software owner can open this. Sign in at the Owner Console."

    def has_permission(self, request, view):
        return isinstance(request.user, SoftwareOwner)


class OwnerView(APIView):
    """Base for every Owner Console endpoint."""

    authentication_classes = [OwnerAuthentication]
    permission_classes = [IsSoftwareOwner]


def _state(owner: SoftwareOwner | None) -> dict:
    if owner:
        return {"signed_in": True, "email": owner.email}
    return {"signed_in": False, "google_client_id": settings.MYERP_GOOGLE_CLIENT_ID}


@method_decorator(csrf_protect, name="dispatch")
class _Open(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


@method_decorator(ensure_csrf_cookie, name="dispatch")
class OwnerSessionView(_Open):
    def get(self, request):
        return Response(_state(owner_from_cookie(request)))


class OwnerSignInView(_Open):
    def post(self, request):
        from accounts import google

        client_id = settings.MYERP_GOOGLE_CLIENT_ID
        if not client_id:
            return Response({"detail": NOT_SET_UP}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            claims = google.verify_credential(str(request.data.get("credential", "")), client_id)
        except ValueError:
            return Response({"detail": FAILED}, status=status.HTTP_400_BAD_REQUEST)
        email = str(claims.get("email", "")).strip().lower()
        if not claims.get("email_verified") or not email:
            return Response({"detail": FAILED}, status=status.HTTP_400_BAD_REQUEST)
        if email not in owner_emails():
            return Response(
                {"detail": f"{email} is not a MyERP software owner account."},
                status=status.HTTP_403_FORBIDDEN,
            )
        response = Response(_state(SoftwareOwner(email)))
        response.set_cookie(
            COOKIE,
            make_cookie(email),
            max_age=settings.SESSION_COOKIE_AGE,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
        return response


class OwnerSignOutView(_Open):
    def post(self, request):
        response = Response(_state(None))
        response.delete_cookie(COOKIE, samesite="Lax")
        return response
