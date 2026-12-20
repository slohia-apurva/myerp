<!-- Generated: 2026-12-20 | Files scanned: 1070 | Token estimate: ~700 -->
# Frontend (frontend/, React 18 + TypeScript + Vite)

No router, no UI library, no state library. Runtime deps: react, react-dom only.

## Entry
index.html → src/main.tsx → App.tsx (1.6k lines: session, top menus, hash routing)
api.ts (fetch wrapper, CSRF, errors)   app.css (all styles)   help/manual.tsx (user manual, 12.6k lines) + Help.tsx

## Routing
`#/page/id/sub/subId` → `routeFromHash()` (App.tsx) → one screen component per page.
Top menus (MastersMenu.tsx): MastersMenu (6 fly-out groups + ImExp), EntryMenu, ReportsMenu, AdminMenu, owner menu.

## Page tree (one .tsx per screen, ~200 files)
```
Masters    Companies, Ledgers, LedgerGroups, Items, ItemGroups, Brands, Units, Parties, Contacts,
           PriceLists, CreditTerms, Terms, SalesPeople, Warehouses, Hsn, PinCodes, Countries, Ports, Numbering…
Purchase   PurchaseOrders(Po*), GoodsReceipts, PurchaseInvoices, DirectBills, DebitNotes, Payments,
           BillsOfEntry, AdvanceLicences, EpcgLicences, SupplierComplaints, Tds*, Gstr2b
Sales      SalesOrders, PickLists, ScanPicking, DeliveryNotes, SalesInvoices, CreditNotes, Receipts,
           Collections, MaterialRequests, ExportDeclarations, Gstr1, EinvoiceEwayStatus
Stock      StockTransfers, CustomerStock, OwnUse, OpeningStock, StockAdjustment, Batches, BatchTrace
Mfg        Boms, ManufacturingOrders, MaterialIssues, ProductionEntries, ProductionPlans, OperatorCopy
Reports    Books, Financials, Payables, Receivables, StockEntries, StockAgeing, BatchCost, *Mis, *Register…
Dashboards Dashboard, PurchaseDashboard, SalesDashboard, WarehouseDashboard, ManufacturingDashboard, OwnerDashboard
Admin      Users, Audit, OwnerConsole, Central, MigrationTools, ErpnextEntries, DataReset
```

## Shared components / hooks
Brand.tsx      PageHeader, Section (titled box), Logo, LevelPicker, Chevron
Master.tsx     FormPage, SidePanel, Fold, openTab, openNewTab, goTo, hashParam
Combobox.tsx   type-to-search picker (every dropdown)
Create.tsx     creatable / useNewName / announceCreated / closeOrStay / closeThisTab ("Create …" from dropdown)
Exchange.tsx   ActionsMenu, useExchange (Import/Export/Print for masters), usePrintMenu (lists/reports)
Connections.tsx Connections box, useSavedDrafts, draftOr ("Open Saved Draft")
Keep.ts        useKept (list page/search state survives navigation)
EntryList.tsx, Pager.tsx, ColumnSearch.tsx, Columns.tsx  paged lists with per-column server search
Attachments.tsx, LedgerPosting.tsx, StockEntries.tsx, ShareWith.tsx, FoldAll.tsx, ErrorNote.tsx

## State flow
```
screen component ── useState / useKept ──► api.ts ──► /api/v1/...
      ▲                                      │
      └──── re-fetch on save; Refresh on tab return (dropdowns reload)
cross-tab: Create.tsx announceCreated → opener tab picks new record
```
Build/check: `npm run build` (tsc -b + vite build).
