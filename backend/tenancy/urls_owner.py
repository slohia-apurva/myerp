from django.urls import path

from tenancy import owner

urlpatterns = [
    path("session/", owner.OwnerSessionView.as_view(), name="owner-session"),
    path("google/", owner.OwnerSignInView.as_view(), name="owner-google"),
    path("logout/", owner.OwnerSignOutView.as_view(), name="owner-logout"),
]
