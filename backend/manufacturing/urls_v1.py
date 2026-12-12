from django.urls import path

from manufacturing import boms, issues, manufacturing_dashboard, orders, picks

urlpatterns = [
    path(
        "companies/<int:pk>/manufacturing-dashboard/",
        manufacturing_dashboard.ManufacturingDashboardView.as_view(),
        name="manufacturing-dashboard",
    ),
    path("boms/", boms.BomListView.as_view(), name="boms"),
    path("boms/<int:pk>/", boms.BomDetailView.as_view(), name="bom"),
    path("boms/<int:pk>/make-default/", boms.BomMakeDefaultView.as_view(), name="bom-default"),
    path(
        "companies/<int:pk>/manufacturing-orders/",
        orders.OrderListView.as_view(),
        name="manufacturing-orders",
    ),
    path(
        "companies/<int:pk>/manufacturing-orders/form/",
        orders.OrderFormView.as_view(),
        name="manufacturing-order-form",
    ),
    path(
        "companies/<int:pk>/manufacturing-orders/materials/",
        orders.OrderMaterialsView.as_view(),
        name="manufacturing-order-materials",
    ),
    path("manufacturing-orders/<int:pk>/", orders.OrderDetailView.as_view(), name="mo"),
    path("manufacturing-orders/<int:pk>/submit/", orders.OrderSubmitView.as_view()),
    path("manufacturing-orders/<int:pk>/cancel/", orders.OrderCancelView.as_view()),
    path("manufacturing-orders/<int:pk>/close/", orders.OrderCloseView.as_view()),
    path("manufacturing-orders/<int:pk>/pdf/", orders.OrderPdfView.as_view()),
    path("manufacturing-orders/<int:pk>/picks/", picks.PicksView.as_view()),
    path("manufacturing-orders/<int:pk>/pick-again/", picks.PickAgainView.as_view()),
    path("manufacturing-orders/<int:pk>/places/", picks.PlacesView.as_view()),
    path("manufacturing-orders/<int:pk>/pick-list/", picks.PickPdfView.as_view()),
    path("manufacturing-orders/<int:pk>/scan/", issues.ScanView.as_view()),
    path("manufacturing-orders/<int:pk>/materials-now/", issues.OrderMaterialsNowView.as_view()),
    path(
        "companies/<int:pk>/material-issues/",
        issues.IssueListView.as_view(),
        name="material-issues",
    ),
    path("material-issues/<int:pk>/", issues.IssueDetailView.as_view(), name="material-issue"),
    path("material-issues/<int:pk>/submit/", issues.IssueSubmitView.as_view()),
    path("material-issues/<int:pk>/cancel/", issues.IssueCancelView.as_view()),
    path("material-issues/<int:pk>/ledger-posting/", issues.IssuePostingView.as_view()),
    path("material-issues/<int:pk>/pdf/", issues.IssuePdfView.as_view()),
    path(
        "companies/<int:pk>/material-returns/",
        issues.ReturnListView.as_view(),
        name="material-returns",
    ),
    path("material-returns/<int:pk>/", issues.ReturnDetailView.as_view(), name="material-return"),
    path("material-returns/<int:pk>/submit/", issues.ReturnSubmitView.as_view()),
    path("material-returns/<int:pk>/cancel/", issues.ReturnCancelView.as_view()),
    path("material-returns/<int:pk>/ledger-posting/", issues.ReturnPostingView.as_view()),
    path("material-returns/<int:pk>/pdf/", issues.ReturnPdfView.as_view()),
]
