from django.urls import path

from fixed_assets import api

urlpatterns = [
    path("companies/<int:pk>/fixed-assets/", api.AssetListView.as_view(), name="fixed-assets"),
    path(
        "companies/<int:pk>/fixed-assets/setup/",
        api.AssetSetupView.as_view(),
        name="fixed-asset-setup",
    ),
    path(
        "companies/<int:pk>/fixed-assets/suppliers/",
        api.AssetSuppliersView.as_view(),
        name="fixed-asset-suppliers",
    ),
    path("fixed-assets/<int:pk>/", api.AssetDetailView.as_view(), name="fixed-asset"),
]
