<!-- Generated: 2026-12-20 | Files scanned: 1070 | Token estimate: ~750 -->
# Data (PostgreSQL 16)

## Databases
platform DB (`default`, app tenancy)  ─┬─ tenant DB `myerp_tenant_<slug>` (all other apps)
                                       └─ one per tenant, added at runtime (tenancy.db.register_tenant_database)

## Platform tables (tenancy)
Tenant, TenantEvent, TenantDocument, HsnCode, State, Country, Port, PinCode, CourierPin,
GstRate, GstUnit, GstRule, TdsSection, Carrier, CentralRequest, CarrierRequest

## Tenant tables (main ones)
core       Company ─< Branch ─< WarehouseLocation; FiscalYear ─< FiscalPeriod; Currency
           LedgerGroup ─< Ledger ─< LedgerOpeningBill
           Item (shared) ─< ItemUnit, ItemGstRate (dated), ItemAccount, ItemPlan; ItemGroup ─< ItemGroupAccount; Brand; Unit
           Batch ─< Package (bags)
           Party (shared) ─< PartyAddress, PartyContact → Contact, PartyBankAccount, PartyProduct, PartyDocument
           CreditTerm ─< CreditTermPart; PriceList ─< PriceListLine; PartyItemPrice; SalesPerson
           NumberSeries/NumberFormat/NumberCounter; Attachment; RecordShare; Notification; MailAccount
           ImportJob; ReportSchedule; PartyVerification*; Erpnext* (migration); QualityCheck*
accounts   User, Role            audit  AuditEntry
buying     PurchaseOrder ─< Line/Charge → GoodsReceipt ─< Line/Putaway → PurchaseInvoice ─< Line/Charge/Due/Tds
           PurchaseReturn, DebitNote; Payment ─< PaymentLine; Tds* (payments, challans, certificates, returns)
           BillOfEntry; AdvanceLicence*, EpcgLicence*; SupplierComplaint*; QualityInspection; Gstr2b*
selling    SalesOrder ─< Line/Charge → PickList ─< Line/PickScan → DeliveryNote ─< Line/Bin/Pallet
           → SalesInvoice ─< Line/Charge/Due/Pallet → CreditNote; Receipt ─< ReceiptLine
           InPlaceTransfer; MaterialRequest; Collection* (schedule, mail, call, promise, dispute, pause)
stock      StockTransfer, CustomerStock, OwnUse, OpeningStock, StockAdjustment (each ─< Line ─< Bin)
manufacturing Bom ─< BomLine/Byproduct; ManufacturingOrder ─< Line/Pick, MoSalesOrder
           MaterialIssue/Return ─< Row; ProductionEntry ─< Put/Use/Byproduct; ProductionPlan ─< Line
posting    VoucherRef ─< GLEntry (→ Ledger), StockMove (→ Item, WarehouseLocation, Batch)
           StockLot ─< StockLotUse (FIFO); StockRevaluation; StockRecost*; CostFollow
shipping   CourierAccount, Shipment ─< TrackingEvent, TrackingRun
insurance  InsurancePolicy ─< TopUp     fixed_assets  FixedAsset

## Invariants
GLEntry / StockMove immutable (cancel = reversal). Money NUMERIC(18,2), qty/rate NUMERIC(18,6).
Unique names on Lower(...) per tenant (shared masters) or per company (ledgers, branches).

## Migrations (299 files)
core 130, buying 70, selling 36, tenancy 21, stock 12, manufacturing 10, accounts 7, posting 6, shipping 4,
audit/insurance/fixed_assets 1 each. Deploy runs `deploy_migrate` (platform + every tenant); must be safe on live prod data.
