from django.urls import include, path

from core.views import WhoAmIView
from tenancy.middleware import choose_group
from tenancy.views import HealthView

urlpatterns = [
    path("api/health/", HealthView.as_view(), name="health"),
    path("api/group/<slug:slug>/", choose_group, name="choose-group"),
    path("api/auth/", include("accounts.urls")),
    # The Owner Console sign-in, outside every customer (tenancy/owner.py).
    path("api/owner/", include("tenancy.urls_owner")),
    # Versioned API for screens and, later, the mobile app (decision 0011).
    path("api/v1/", include("accounts.urls_v1")),
    path("api/v1/", include("core.urls_v1")),
    path("api/v1/", include("audit.urls_v1")),
    path("api/v1/", include("shipping.urls_v1")),
    path("api/v1/", include("insurance.urls_v1")),
    path("api/v1/", include("fixed_assets.urls_v1")),
    path("api/v1/", include("buying.urls_v1")),
    path("api/v1/", include("posting.urls_v1")),
    path("api/v1/", include("selling.urls_v1")),
    path("api/v1/", include("stock.urls_v1")),
    path("api/v1/", include("manufacturing.urls_v1")),
    path("api/whoami/", WhoAmIView.as_view(), name="whoami"),
]
