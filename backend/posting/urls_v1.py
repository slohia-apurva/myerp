from django.urls import path

from posting import (
    api,
    books,
    connections,
    financials,
    financials_pdf,
    ledger_pdf,
    owner_dashboard,
    reports,
    trace,
)

urlpatterns = [
    path(
        "companies/<int:pk>/owner-dashboard/",
        owner_dashboard.OwnerDashboardView.as_view(),
        name="owner-dashboard",
    ),
    path("postings/", api.PostingsView.as_view(), name="postings"),
    path("companies/<int:pk>/ask-ledgers/", api.AskLedgersView.as_view(), name="ask-ledgers"),
    path("batches/<int:pk>/trace/", trace.BatchTraceView.as_view(), name="batch-trace"),
    path(
        "companies/<int:pk>/connections/<str:kind>/<int:entry>/",
        connections.ConnectionsView.as_view(),
        name="connections",
    ),
    path(
        "companies/<int:pk>/stock-entries/",
        api.StockEntriesView.as_view(),
        name="stock-entries",
    ),
    path("bins/<int:pk>/", api.BinContentsView.as_view(), name="bin-contents"),
    path(
        "companies/<int:pk>/cost-follow/",
        api.CostFollowView.as_view(),
        name="cost-follow",
    ),
    path(
        "companies/<int:pk>/stock-summary/",
        reports.StockSummaryView.as_view(),
        name="stock-summary",
    ),
    path(
        "companies/<int:pk>/stock-ledger/",
        reports.StockLedgerView.as_view(),
        name="stock-ledger",
    ),
    path(
        "companies/<int:pk>/item-stock/",
        reports.ItemStockView.as_view(),
        name="item-stock",
    ),
    path(
        "companies/<int:pk>/trial-balance/",
        books.TrialBalanceView.as_view(),
        name="trial-balance",
    ),
    path(
        "companies/<int:pk>/balance-sheet/",
        financials.BalanceSheetView.as_view(),
        name="balance-sheet",
    ),
    path(
        "companies/<int:pk>/balance-sheet/pdf/",
        financials_pdf.BalanceSheetPdfView.as_view(),
        name="balance-sheet-pdf",
    ),
    path(
        "companies/<int:pk>/profit-and-loss/",
        financials.ProfitAndLossView.as_view(),
        name="profit-and-loss",
    ),
    path(
        "companies/<int:pk>/profit-and-loss/pdf/",
        financials_pdf.ProfitAndLossPdfView.as_view(),
        name="profit-and-loss-pdf",
    ),
    path(
        "companies/<int:pk>/ledger-statement/",
        books.LedgerStatementView.as_view(),
        name="ledger-statement",
    ),
    path(
        "companies/<int:pk>/ledger-statement/pdf/",
        ledger_pdf.LedgerStatementPdfView.as_view(),
        name="ledger-statement-pdf",
    ),
]
