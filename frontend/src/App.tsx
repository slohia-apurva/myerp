import {
  lazy,
  type ReactNode,
  Suspense,
  useCallback,
  useEffect,
  useState,
} from "react";
import { api, ApiError, Session, SignedIn } from "./api";
import { setCanAddMasters, setWorkingCompany } from "./Create";
import "./app.css";
import { Logo } from "./Brand";
import {
  AdminMenu,
  CompanyPicker,
  EntryMenu,
  MastersMenu,
  ReportsMenu,
  useCurrentCompany,
} from "./MastersMenu";
import { NotificationBell } from "./Notifications";
import { SignIn } from "./Login";
import { helpTopicFor } from "./help/topic";
import { ErrorNote } from "./ErrorNote";
import "./Saved"; // the "Record Saved" pop-up after every Save / Submit
import { ScreenLoadGuard } from "./NewVersion";

// Each screen is fetched when it is first opened, instead of everything in one
// file of 1.35 MB before anything shows (2026-11-25). The browser then keeps it.
const HelpPage = lazy(() =>
  import("./help/Help").then((m) => ({ default: m.HelpPage })),
);
const CompaniesPage = lazy(() =>
  import("./Companies").then((m) => ({ default: m.CompaniesPage })),
);
const CompanyPage = lazy(() =>
  import("./Companies").then((m) => ({ default: m.CompanyPage })),
);
const LedgerGroupsPage = lazy(() =>
  import("./LedgerGroups").then((m) => ({ default: m.LedgerGroupsPage })),
);
const CreditTermsPage = lazy(() =>
  import("./CreditTerms").then((m) => ({ default: m.CreditTermsPage })),
);
const PriceListsPage = lazy(() =>
  import("./PriceLists").then((m) => ({ default: m.PriceListsPage })),
);
const TermsPage = lazy(() =>
  import("./Terms").then((m) => ({ default: m.TermsPage })),
);
const Dashboard = lazy(() =>
  import("./Dashboard").then((m) => ({ default: m.Dashboard })),
);
const BomsPage = lazy(() =>
  import("./Boms").then((m) => ({ default: m.BomsPage })),
);
const ItemsPage = lazy(() =>
  import("./Items").then((m) => ({ default: m.ItemsPage })),
);
const LedgersPage = lazy(() =>
  import("./Ledgers").then((m) => ({ default: m.LedgersPage })),
);
const GroupCompaniesPage = lazy(() =>
  import("./GroupCompanies").then((m) => ({ default: m.GroupCompaniesPage })),
);
const GstPortalPage = lazy(() =>
  import("./GstPortal").then((m) => ({ default: m.GstPortalPage })),
);
const ReportSchedulesPage = lazy(() =>
  import("./ReportSchedules").then((m) => ({ default: m.ReportSchedulesPage })),
);
const BillReadingPage = lazy(() =>
  import("./BillReading").then((m) => ({ default: m.BillReadingPage })),
);
const DataResetPage = lazy(() =>
  import("./DataReset").then((m) => ({ default: m.DataResetPage })),
);
const MigrationToolsPage = lazy(() =>
  import("./MigrationTools").then((m) => ({ default: m.MigrationToolsPage })),
);
const HsnPage = lazy(() =>
  import("./Hsn").then((m) => ({ default: m.HsnPage })),
);
const UnitsPage = lazy(() =>
  import("./Units").then((m) => ({ default: m.UnitsPage })),
);
const RolesPage = lazy(() =>
  import("./Users").then((m) => ({ default: m.RolesPage })),
);
const UsersPage = lazy(() =>
  import("./Users").then((m) => ({ default: m.UsersPage })),
);
const TransportersPage = lazy(() =>
  import("./Transporters").then((m) => ({ default: m.TransportersPage })),
);
const FixedAssetsPage = lazy(() =>
  import("./FixedAssets").then((m) => ({ default: m.FixedAssetsPage })),
);
const InsurancePage = lazy(() =>
  import("./Insurance").then((m) => ({ default: m.InsurancePage })),
);
const WarehousesPage = lazy(() =>
  import("./Warehouses").then((m) => ({ default: m.WarehousesPage })),
);
const BatchesPage = lazy(() =>
  import("./Batches").then((m) => ({ default: m.BatchesPage })),
);
const ReminderSchedulePage = lazy(() =>
  import("./ReminderSchedule").then((m) => ({
    default: m.ReminderSchedulePage,
  })),
);
const CollectionSchedulePage = lazy(() =>
  import("./CollectionSchedule").then((m) => ({
    default: m.CollectionSchedulePage,
  })),
);
const MailTemplatesPage = lazy(() =>
  import("./MailTemplates").then((m) => ({ default: m.MailTemplatesPage })),
);
const BrandsPage = lazy(() =>
  import("./Brands").then((m) => ({ default: m.BrandsPage })),
);
const NameListPage = lazy(() =>
  import("./NameList").then((m) => ({ default: m.NameListPage })),
);
const QualityCheckListsPage = lazy(() =>
  import("./QualityCheckLists").then((m) => ({
    default: m.QualityCheckListsPage,
  })),
);
const QualitySettingsPage = lazy(() =>
  import("./QualityCheckLists").then((m) => ({
    default: m.QualitySettingsPage,
  })),
);
const ContactsPage = lazy(() =>
  import("./Contacts").then((m) => ({ default: m.ContactsPage })),
);
const SalesPeoplePage = lazy(() =>
  import("./SalesPeople").then((m) => ({ default: m.SalesPeoplePage })),
);
const ItemGroupsPage = lazy(() =>
  import("./ItemGroups").then((m) => ({ default: m.ItemGroupsPage })),
);
const OwnerConsolePage = lazy(() =>
  import("./OwnerConsole").then((m) => ({ default: m.OwnerConsolePage })),
);
const PortsPage = lazy(() => import("./Ports").then((m) => ({ default: m.PortsPage })));
const ExportDeclarationsPage = lazy(() => import("./ExportDeclarations").then((m) => ({ default: m.ExportDeclarationsPage })));
const CountriesPage = lazy(() =>
  import("./Countries").then((m) => ({ default: m.CountriesPage })),
);
const PinCodesPage = lazy(() =>
  import("./PinCodes").then((m) => ({ default: m.PinCodesPage })),
);
const RequestAdditionPage = lazy(() =>
  import("./RequestAddition").then((m) => ({ default: m.RequestAdditionPage })),
);
const StockCheckPage = lazy(() =>
  import("./StockCheck").then((m) => ({ default: m.StockCheckPage })),
);
const StockTransfersPage = lazy(() =>
  import("./StockTransfers").then((m) => ({ default: m.StockTransfersPage })),
);
const CustomerStockPage = lazy(() =>
  import("./CustomerStock").then((m) => ({ default: m.CustomerStockPage })),
);
const MaterialIssuesPage = lazy(() =>
  import("./MaterialIssues").then((m) => ({ default: m.MaterialIssuesPage })),
);
const ProductionPlansPage = lazy(() =>
  import("./ProductionPlans").then((m) => ({ default: m.ProductionPlansPage })),
);
const ProductionEntriesPage = lazy(() =>
  import("./ProductionEntries").then((m) => ({
    default: m.ProductionEntriesPage,
  })),
);
const MaterialReturnsPage = lazy(() =>
  import("./MaterialIssues").then((m) => ({ default: m.MaterialReturnsPage })),
);
const OwnUsePage = lazy(() =>
  import("./OwnUse").then((m) => ({ default: m.OwnUsePage })),
);
const QualityInspectionsPage = lazy(() =>
  import("./QualityInspections").then((m) => ({
    default: m.QualityInspectionsPage,
  })),
);
const ErpnextMonthsPage = lazy(() =>
  import("./ErpnextMonths").then((m) => ({ default: m.ErpnextMonthsPage })),
);
const ErpnextEntriesPage = lazy(() =>
  import("./ErpnextEntries").then((m) => ({ default: m.ErpnextEntriesPage })),
);
const OpeningStockPage = lazy(() =>
  import("./OpeningStock").then((m) => ({ default: m.OpeningStockPage })),
);
const StockAdjustmentPage = lazy(() =>
  import("./StockAdjustment").then((m) => ({ default: m.StockAdjustmentPage })),
);
const ManufacturingOrdersPage = lazy(() =>
  import("./ManufacturingOrders").then((m) => ({
    default: m.ManufacturingOrdersPage,
  })),
);
const StockLedgerPage = lazy(() =>
  import("./Reports").then((m) => ({ default: m.StockLedgerPage })),
);
const ProcurementTrackerPage = lazy(() =>
  import("./PurchaseReports").then((m) => ({
    default: m.ProcurementTrackerPage,
  })),
);
const ReceivablesPage = lazy(() =>
  import("./Receivables").then((m) => ({ default: m.ReceivablesPage })),
);
const PayablesPage = lazy(() =>
  import("./Payables").then((m) => ({ default: m.PayablesPage })),
);
const PendingSalesOrdersPage = lazy(() =>
  import("./SalesReports").then((m) => ({
    default: m.PendingSalesOrdersPage,
  })),
);
const Gstr1Page = lazy(() =>
  import("./Gstr1").then((m) => ({ default: m.Gstr1Page })),
);
const GrossMarginPage = lazy(() =>
  import("./GrossMargin").then((m) => ({ default: m.GrossMarginPage })),
);
const CustomerSalesSummaryPage = lazy(() =>
  import("./CustomerSalesSummary").then((m) => ({
    default: m.CustomerSalesSummaryPage,
  })),
);
const SalesPriceHistoryPage = lazy(() =>
  import("./SalesPriceHistory").then((m) => ({
    default: m.SalesPriceHistoryPage,
  })),
);
const SalesMisPage = lazy(() =>
  import("./SalesMis").then((m) => ({
    default: m.SalesMisPage,
  })),
);
const TdsDeductedByCustomersPage = lazy(() =>
  import("./TdsDeductedByCustomers").then((m) => ({
    default: m.TdsDeductedByCustomersPage,
  })),
);
const CustomersGoneQuietPage = lazy(() =>
  import("./CustomersGoneQuiet").then((m) => ({
    default: m.CustomersGoneQuietPage,
  })),
);
const EinvoiceEwayStatusPage = lazy(() =>
  import("./EinvoiceEwayStatus").then((m) => ({
    default: m.EinvoiceEwayStatusPage,
  })),
);
const CollectionsPage = lazy(() =>
  import("./Collections").then((m) => ({ default: m.CollectionsPage })),
);
const PaymentDueCashInflowPage = lazy(() =>
  import("./PaymentDueCashInflow").then((m) => ({
    default: m.PaymentDueCashInflowPage,
  })),
);
const SalesmanSalesPage = lazy(() =>
  import("./SalesmanSales").then((m) => ({
    default: m.SalesmanSalesPage,
  })),
);
const OrderDeliveryBillMatchPage = lazy(() =>
  import("./OrderDeliveryBillMatch").then((m) => ({
    default: m.OrderDeliveryBillMatchPage,
  })),
);
const SalesOrderTrackerPage = lazy(() =>
  import("./SalesOrderTracker").then((m) => ({
    default: m.SalesOrderTrackerPage,
  })),
);
const SalesRateVariancePage = lazy(() =>
  import("./SalesRateVariance").then((m) => ({
    default: m.SalesRateVariancePage,
  })),
);
const SalesRegisterPage = lazy(() =>
  import("./SalesRegister").then((m) => ({
    default: m.SalesRegisterPage,
  })),
);
const ItemSalesAnalysisPage = lazy(() =>
  import("./ItemSalesAnalysis").then((m) => ({
    default: m.ItemSalesAnalysisPage,
  })),
);
const SalesReturnsCreditNotesPage = lazy(() =>
  import("./SalesReturnsCreditNotes").then((m) => ({
    default: m.SalesReturnsCreditNotesPage,
  })),
);
const PendingDespatchPage = lazy(() =>
  import("./SalesReports").then((m) => ({
    default: m.PendingDespatchPage,
  })),
);
const PendingPurchaseOrdersPage = lazy(() =>
  import("./PurchaseReports").then((m) => ({
    default: m.PendingPurchaseOrdersPage,
  })),
);
const Gstr2bPage = lazy(() =>
  import("./Gstr2b").then((m) => ({ default: m.Gstr2bPage })),
);
const PurchasePriceHistoryPage = lazy(() =>
  import("./PurchasePriceHistory").then((m) => ({
    default: m.PurchasePriceHistoryPage,
  })),
);
const ReceiptMatchPage = lazy(() =>
  import("./ReceiptMatch").then((m) => ({ default: m.ReceiptMatchPage })),
);
const SupplierComplaintsAnalysisPage = lazy(() =>
  import("./SupplierComplaintsAnalysis").then((m) => ({
    default: m.SupplierComplaintsAnalysisPage,
  })),
);
const SupplierPerformancePage = lazy(() =>
  import("./SupplierPerformance").then((m) => ({
    default: m.SupplierPerformancePage,
  })),
);
const PurchaseMisPage = lazy(() =>
  import("./PurchaseMis").then((m) => ({ default: m.PurchaseMisPage })),
);
const PaymentDueCashOutflowPage = lazy(() =>
  import("./PaymentDueCashOutflow").then((m) => ({
    default: m.PaymentDueCashOutflowPage,
  })),
);
const GoodsDueReorderPage = lazy(() =>
  import("./GoodsDueReorder").then((m) => ({ default: m.GoodsDueReorderPage })),
);
const PurchaseReturnsDebitNotesPage = lazy(() =>
  import("./PurchaseReturnsDebitNotes").then((m) => ({
    default: m.PurchaseReturnsDebitNotesPage,
  })),
);
const RateVariancePage = lazy(() =>
  import("./RateVariance").then((m) => ({ default: m.RateVariancePage })),
);
const SupplierPurchaseSummaryPage = lazy(() =>
  import("./SupplierPurchaseSummary").then((m) => ({
    default: m.SupplierPurchaseSummaryPage,
  })),
);
const ItemPurchaseAnalysisPage = lazy(() =>
  import("./ItemPurchaseAnalysis").then((m) => ({
    default: m.ItemPurchaseAnalysisPage,
  })),
);
const TdsCertificatesReportPage = lazy(() =>
  import("./TdsCertificates").then((m) => ({
    default: m.TdsCertificatesReportPage,
  })),
);
const TdsRegisterPage = lazy(() =>
  import("./TdsRegister").then((m) => ({ default: m.TdsRegisterPage })),
);
const PartyReplyPage = lazy(() =>
  import("./PartyReply").then((m) => ({ default: m.PartyReplyPage })),
);
const PartyVerificationPage = lazy(() =>
  import("./PartyVerification").then((m) => ({
    default: m.PartyVerificationPage,
  })),
);
const RcmRegisterPage = lazy(() =>
  import("./RcmRegister").then((m) => ({ default: m.RcmRegisterPage })),
);
const PurchaseRegisterPage = lazy(() =>
  import("./PurchaseReports").then((m) => ({
    default: m.PurchaseRegisterPage,
  })),
);
const ExpensesAgainstBillsPage = lazy(() =>
  import("./PurchaseReports").then((m) => ({
    default: m.ExpensesAgainstBillsPage,
  })),
);
const StockAgeingPage = lazy(() =>
  import("./StockAgeing").then((m) => ({ default: m.StockAgeingPage })),
);
const BatchCostPage = lazy(() =>
  import("./BatchCost").then((m) => ({ default: m.BatchCostPage })),
);
const ItemSetupCheckPage = lazy(() =>
  import("./ItemSetupCheck").then((m) => ({ default: m.ItemSetupCheckPage })),
);
const CustomerItemStockPage = lazy(() =>
  import("./CustomerItemStock").then((m) => ({
    default: m.CustomerItemStockPage,
  })),
);
const CustomerItemSummaryPage = lazy(() =>
  import("./CustomerItemSummary").then((m) => ({
    default: m.CustomerItemSummaryPage,
  })),
);
const StockSummaryPage = lazy(() =>
  import("./Reports").then((m) => ({ default: m.StockSummaryPage })),
);
const LedgerStatementPage = lazy(() =>
  import("./Books").then((m) => ({ default: m.LedgerStatementPage })),
);
const TrialBalancePage = lazy(() =>
  import("./Books").then((m) => ({ default: m.TrialBalancePage })),
);
const BalanceSheetPage = lazy(() =>
  import("./Financials").then((m) => ({ default: m.BalanceSheetPage })),
);
const ProfitAndLossPage = lazy(() =>
  import("./Financials").then((m) => ({ default: m.ProfitAndLossPage })),
);
const PurchaseOrdersPage = lazy(() =>
  import("./PurchaseOrders").then((m) => ({ default: m.PurchaseOrdersPage })),
);
const SalesOrdersPage = lazy(() =>
  import("./SalesOrders").then((m) => ({ default: m.SalesOrdersPage })),
);
const ScanPickingPage = lazy(() =>
  import("./ScanPicking").then((m) => ({ default: m.ScanPickingPage })),
);
const PickListsPage = lazy(() =>
  import("./PickLists").then((m) => ({ default: m.PickListsPage })),
);
const DeliveryNotesPage = lazy(() =>
  import("./DeliveryNotes").then((m) => ({ default: m.DeliveryNotesPage })),
);
const SalesInvoicesPage = lazy(() =>
  import("./SalesInvoices").then((m) => ({ default: m.SalesInvoicesPage })),
);
const MaterialRequestsPage = lazy(() =>
  import("./MaterialRequests").then((m) => ({
    default: m.MaterialRequestsPage,
  })),
);
const CreditNotesPage = lazy(() =>
  import("./CreditNotes").then((m) => ({ default: m.CreditNotesPage })),
);
const BatchTracePage = lazy(() =>
  import("./BatchTrace").then((m) => ({ default: m.BatchTracePage })),
);
const BinContentsPage = lazy(() =>
  import("./BinContents").then((m) => ({ default: m.BinContentsPage })),
);
const GoodsReceiptsPage = lazy(() =>
  import("./GoodsReceipts").then((m) => ({ default: m.GoodsReceiptsPage })),
);
const PurchaseInvoicesPage = lazy(() =>
  import("./PurchaseInvoices").then((m) => ({
    default: m.PurchaseInvoicesPage,
  })),
);
const PurchaseReturnsPage = lazy(() =>
  import("./PurchaseReturns").then((m) => ({ default: m.PurchaseReturnsPage })),
);
const DebitNotesPage = lazy(() =>
  import("./DebitNotes").then((m) => ({ default: m.DebitNotesPage })),
);
const TransactionCertificatesPage = lazy(() =>
  import("./TransactionCertificates").then((m) => ({
    default: m.TransactionCertificatesPage,
  })),
);
const SupplierComplaintsPage = lazy(() =>
  import("./SupplierComplaints").then((m) => ({
    default: m.SupplierComplaintsPage,
  })),
);
const AdvanceLicencesPage = lazy(() =>
  import("./AdvanceLicences").then((m) => ({ default: m.AdvanceLicencesPage })),
);
const EpcgLicencesPage = lazy(() =>
  import("./EpcgLicences").then((m) => ({ default: m.EpcgLicencesPage })),
);
const BillsOfEntryPage = lazy(() =>
  import("./BillsOfEntry").then((m) => ({ default: m.BillsOfEntryPage })),
);
const PaymentsPage = lazy(() =>
  import("./Payments").then((m) => ({ default: m.PaymentsPage })),
);
const Form131Page = lazy(() =>
  import("./Form131").then((m) => ({ default: m.Form131Page })),
);
const ReceiptsPage = lazy(() =>
  import("./Receipts").then((m) => ({ default: m.ReceiptsPage })),
);
const TdsPaymentsPage = lazy(() =>
  import("./TdsPayments").then((m) => ({ default: m.TdsPaymentsPage })),
);
const ContraEntriesPage = lazy(() =>
  import("./ContraEntries").then((m) => ({ default: m.ContraEntriesPage })),
);
const JournalEntriesPage = lazy(() =>
  import("./JournalEntries").then((m) => ({ default: m.JournalEntriesPage })),
);
const TdsAdjustmentsPage = lazy(() =>
  import("./TdsAdjustments").then((m) => ({ default: m.TdsAdjustmentsPage })),
);
const TdsCheckPage = lazy(() =>
  import("./TdsCheck").then((m) => ({ default: m.TdsCheckPage })),
);
const ComplaintReplyPage = lazy(() =>
  import("./ComplaintReply").then((m) => ({ default: m.ComplaintReplyPage })),
);
const SupplierReplyPage = lazy(() =>
  import("./SupplierReply").then((m) => ({ default: m.SupplierReplyPage })),
);

type Page =
  | "home"
  | "users"
  | "roles"
  | "companies"
  | "credit-terms"
  | "price-lists"
  | "terms"
  | "mail-templates"
  | "reminder-schedule"
  | "collection-schedule"
  | "units"
  | "item-groups"
  | "brands"
  | "origins"
  | "certifications"
  | "certification-bodies"
  | "quality-check-lists"
  | "quality-settings"
  | "sales-people"
  | "contacts"
  | "batches"
  | "items"
  | "boms"
  | "hsn"
  | "reset"
  | "bill-reading"
  | "gst-portal"
  | "group-companies"
  | "migration"
  | "request-addition"
  | "countries"
  | "ports"
  | "export-declarations"
  | "pin-codes"
  | "help"
  | "bins"
  | "report-schedules";
/** The screens under "Reports" in the top menu. */
const REPORTS = [
  "stock-summary",
  "stock-ledger",
  "batch-cost",
  "stock-ageing",
  "item-setup-check",
  "customer-item-stock",
  "customer-item-summary",
  "trial-balance",
  "ledger-statement",
  "balance-sheet",
  "profit-and-loss",
  "pending-purchase-orders",
  "pending-sales-orders",
  "pending-despatch",
  "sales-register",
  "sales-rate-variance",
  "sales-order-tracker",
  "order-delivery-bill-match",
  "salesman-sales",
  "payment-due-cash-inflow",
  "collections",
  "einvoice-eway-status",
  "customers-gone-quiet",
  "tds-deducted-by-customers",
  "sales-mis",
  "sales-price-history",
  "gross-margin",
  "customer-sales-summary",
  "item-sales-analysis",
  "sales-returns-credit-notes",
  "gstr-1",
  "procurement-tracker",
  "purchase-register",
  "expenses-against-bills",
  "gstr-2b",
  "tds-register",
  "tds-certificates",
  "form-131",
  "item-purchase-analysis",
  "supplier-purchase-summary",
  "rate-variance",
  "purchase-price-history",
  "order-receipt-bill-match",
  "supplier-performance",
  "supplier-complaints-analysis",
  "purchase-returns-debit-notes",
  "goods-due-reorder",
  "payment-due-cash-outflow",
  "purchase-mis",
  "reverse-charge-register",
  "accounts-payable",
  "accounts-receivable",
];
type Route = {
  page: Page;
  id?: number;
  sub?: string;
  subId?: number;
  topic?: string;
};

function routeFromHash(): Route {
  const [page, id, sub, subId] = window.location.hash
    .replace(/^#\/?/, "")
    .split("?")[0]
    .split("/");
  if (page === "companies")
    return {
      page,
      id: id ? Number(id) : undefined,
      sub,
      subId: subId ? Number(subId) : undefined,
    };
  if (page === "help") return { page, topic: id };
  if (page === "bins" || page === "report-schedules")
    return { page, id: Number(id) || undefined };
  // The retention sample label QR opens #/batches/<id>/trace: keep that address.
  if (page === "batches" && sub === "trace")
    return { page: "batches", id: Number(id) || undefined, sub };
  return {
    page:
      page === "users" ||
      page === "roles" ||
      page === "credit-terms" ||
      page === "price-lists" ||
      page === "terms" ||
      page === "mail-templates" ||
      page === "reminder-schedule" ||
      page === "collection-schedule" ||
      page === "units" ||
      page === "item-groups" ||
      page === "brands" ||
      page === "origins" ||
      page === "certifications" ||
      page === "certification-bodies" ||
      page === "quality-check-lists" ||
      page === "quality-settings" ||
      page === "sales-people" ||
      page === "contacts" ||
      page === "batches" ||
      page === "hsn" ||
      page === "items" ||
      page === "boms" ||
      page === "reset" ||
      page === "bill-reading" ||
      page === "gst-portal" ||
      page === "group-companies" ||
      page === "migration" ||
      page === "request-addition" ||
      page === "countries" ||
      page === "ports" ||
      page === "export-declarations" ||
      page === "pin-codes"
        ? page
        : "home",
  };
}

/** While a screen's own file is on its way: the page's empty band, so nothing jumps. */
function Opening({ children }: { children: ReactNode }) {
  return (
    <ScreenLoadGuard>
      <Suspense fallback={<section className="page" aria-busy="true" />}>{children}</Suspense>
    </ScreenLoadGuard>
  );
}

const isOwnerConsole = () => /^#\/owner(\/|$|\?)/.test(window.location.hash);

export function App() {
  // The Owner Console: the software owner's own sign-in, outside every customer (OwnerConsole.tsx).
  const [owner, setOwner] = useState(isOwnerConsole);
  useEffect(() => {
    const onHash = () => setOwner(isOwnerConsole());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  if (owner)
    return (
      <Opening>
        <OwnerConsolePage />
      </Opening>
    );
  // The supplier's page from a mailed order: no sign-in (SupplierReply.tsx).
  const reply = window.location.hash.match(/^#\/po-reply\/([\w-]+)/);
  if (reply)
    return (
      <Opening>
        <SupplierReplyPage token={reply[1]} />
      </Opening>
    );
  // The supplier's page from a mailed complaint: no sign-in (ComplaintReply.tsx).
  const complaint = window.location.hash.match(/^#\/complaint-reply\/([\w-]+)/);
  if (complaint)
    return (
      <Opening>
        <ComplaintReplyPage token={complaint[1]} />
      </Opening>
    );
  return <Signed />;
}

function Signed() {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Session>("auth/session/")
      .then(setSession)
      .catch((err: ApiError) =>
        setError(
          err.status === 404 ? "Unknown company group address." : err.message,
        ),
      );
  }, []);
  const onChange = useCallback((s: Session) => {
    // Signing in always starts at the dashboard, not wherever the address bar was left.
    if (s.signed_in) window.location.hash = "#/";
    setSession(s);
  }, []);

  if (session?.signed_in)
    return <Shell session={session} onSignOut={onChange} />;
  return (
    <main className="narrow">
      <h1 className="login-logo">
        <Logo size={40} />
      </h1>
      <ErrorNote error={error} />
      {session === null ? (
        !error && <p>Loading…</p>
      ) : (
        <SignIn clientId={session.google_client_id} onChange={onChange} />
      )}
    </main>
  );
}

function Shell({
  session,
  onSignOut,
}: {
  session: SignedIn;
  onSignOut: (s: Session) => void;
}) {
  const [{ page, id, sub, subId, topic }, setRoute] =
    useState<Route>(routeFromHash);
  useEffect(() => {
    const onHash = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  // The Shipments screen is gone (Sidharth, 2026-12-01): shipments live on the sales invoices.
  useEffect(() => {
    if (page === "companies" && id && sub === "shipments")
      window.location.replace(
        `#/companies/${id}/sales-invoices?show=in_transit`,
      );
  }, [page, id, sub]);
  setCanAddMasters(session.permissions.includes("masters.edit")); // "Create …" in dropdowns (Create.tsx)
  const canManageUsers = session.permissions.includes("users.manage");
  const canMigrate =
    Boolean(session.migration_tools) &&
    session.permissions.includes("masters.edit") &&
    session.permissions.includes("masters.import");
  const canSeeMasters = session.permissions.includes("masters.view");
  const canSeePurchase = session.permissions.includes("purchase.view");
  const canSeeSales = session.permissions.includes("sales.view");
  const canSeeStock = session.permissions.includes("stock.view");
  const canSeeProduction = session.permissions.includes("production.view");
  const canSeeBooks = session.permissions.includes("accounts.view");
  const canSeeQuality =
    session.user.is_owner || session.permissions.includes("quality.view");
  // Goods are received by purchase or by the stores (stock rights).
  const canReceive =
    canSeePurchase || session.permissions.includes("stock.view");
  const current = useCurrentCompany(
    page === "companies" ? id : undefined,
    canSeeMasters,
  );
  setWorkingCompany(current.company?.id); // "Create …" of a shared customer or supplier (Create.tsx)
  const signOut = () => {
    // Stop Google from signing the person straight back in on this browser.
    if ("google" in window) google.accounts.id.disableAutoSelect();
    api<Session>("auth/logout/", {}).then(onSignOut);
  };
  const link = (target: Page, label: string) => (
    <a
      href={`#/${target === "home" ? "" : target}`}
      className={page === target ? "active" : ""}
    >
      {label}
    </a>
  );

  return (
    <>
      <header className="topbar">
        <a href="#/" className="home-link" aria-label="MyERP home">
          <Logo />
        </a>
        <nav aria-label="Modules">
          {link("home", "Dashboard")}
          {canSeeMasters && (
            <MastersMenu
              active={
                page === "credit-terms" ||
                page === "price-lists" ||
                page === "terms" ||
                page === "mail-templates" ||
                page === "reminder-schedule" ||
                page === "collection-schedule" ||
                page === "units" ||
                page === "item-groups" ||
                page === "brands" ||
                page === "origins" ||
                page === "certifications" ||
                page === "certification-bodies" ||
                page === "quality-check-lists" ||
                page === "export-declarations" ||
                page === "sales-people" ||
                page === "contacts" ||
                page === "batches" ||
                page === "items" ||
                page === "boms" ||
                (page === "companies" &&
                  (sub === "ledgers" ||
                    sub === "groups" ||
                    sub === "couriers" ||
                    sub === "insurance" ||
                    sub === "fixed-assets" ||
                    sub === "warehouses" ||
                    sub === "party-verification" ||
                    sub === "advance-licences" ||
                    sub === "epcg-licences"))
              }
              company={current.company}
              canSeeMasters={canSeeMasters}
              canSeePurchase={
                canSeePurchase &&
                !!current.company?.modules.includes("purchase")
              }
            />
          )}
          {((canReceive && current.company?.modules.includes("purchase")) ||
            (canSeeSales && current.company?.modules.includes("sales")) ||
            (canSeeStock && current.company?.modules.includes("stock"))) &&
            current.company && (
              <EntryMenu
                purchase={
                  canReceive && current.company.modules.includes("purchase")
                }
                sales={canSeeSales && current.company.modules.includes("sales")}
                stock={canSeeStock && current.company.modules.includes("stock")}
                production={
                  canSeeProduction &&
                  current.company.modules.includes("production")
                }
                active={
                  page === "companies" &&
                  (sub === "manufacturing-orders" ||
                    sub === "material-issues" ||
                    sub === "material-returns" ||
                    sub === "production-entries" ||
                    sub === "production-plans" ||
                    sub === "stock-transfers" ||
                    sub === "stock-receipts" ||
                    sub === "stock-deliveries" ||
                    sub === "own-use" ||
                    sub === "quality-inspections" ||
                    sub === "opening-stock" ||
                    sub === "stock-adjustments" ||
                    sub === "sales-orders" ||
                    sub === "pick-lists" ||
                    sub === "scan-picking" ||
                    sub === "delivery-notes" ||
                    sub === "sales-invoices" ||
                    sub === "credit-notes" ||
                    sub === "material-requests" ||
                    sub === "purchase-orders" ||
                    sub === "goods-receipts" ||
                    sub === "purchase-invoices" ||
                    sub === "purchase-returns" ||
                    sub === "debit-notes" ||
                    sub === "bills-of-entry" ||
                    sub === "supplier-complaints" ||
                    sub === "transaction-certificates" ||
                    sub === "payments" ||
                    sub === "receipts" ||
                    sub === "contra-entries" ||
                    sub === "journal-entries" ||
                    sub === "tds-adjustments" ||
                    sub === "tds-payments" ||
                    sub === "tds-check" ||
                    sub === "stock-check")
                }
                company={current.company}
                orders={canSeePurchase}
                tds={canSeeBooks || session.user.is_owner}
                quality={
                  canSeeQuality && current.company.modules.includes("purchase")
                }
                owner={session.user.is_owner}
              />
            )}
          {(canSeeStock ||
            canSeeBooks ||
            (canSeePurchase &&
              current.company?.modules.includes("purchase"))) &&
            current.company && (
              <ReportsMenu
                active={page === "companies" && REPORTS.includes(sub ?? "")}
                company={current.company}
                stock={canSeeStock}
                books={canSeeBooks}
                purchase={
                  canSeePurchase && current.company.modules.includes("purchase")
                }
                sales={canSeeSales && current.company.modules.includes("sales")}
              />
            )}
          {
            <AdminMenu
              active={
                page === "report-schedules" ||
                page === "users" ||
                page === "roles" ||
                page === "reset" ||
                page === "bill-reading" ||
                page === "quality-settings" ||
                page === "gst-portal" ||
                page === "group-companies" ||
                page === "migration" ||
                (page === "companies" &&
                  ![
                    "ledgers",
                    "groups",
                    "couriers",
                    "insurance",
                    "fixed-assets",
                    "warehouses",
                    "party-verification",
                    "sales-orders",
                    "pick-lists",
                    "scan-picking",
                    "delivery-notes",
                    "sales-invoices",
                    "credit-notes",
                    "material-requests",
                    "purchase-orders",
                    "goods-receipts",
                    "purchase-invoices",
                    "purchase-returns",
                    "debit-notes",
                    "bills-of-entry",
                    "advance-licences",
                    "epcg-licences",
                    "supplier-complaints",
                    "transaction-certificates",
                    "payments",
                    "receipts",
                    "contra-entries",
                    "journal-entries",
                    "tds-adjustments",
                    "tds-payments",
                    "tds-check",
                    "stock-check",
                    "stock-transfers",
                    "stock-receipts",
                    "stock-deliveries",
                    "own-use",
                    "quality-inspections",
                    "opening-stock",
                    "stock-adjustments",
                    "manufacturing-orders",
                    "material-issues",
                    "material-returns",
                    "production-entries",
                    "production-plans",
                    ...REPORTS,
                  ].includes(sub ?? ""))
              }
              canSeeMasters={canSeeMasters}
              canManageUsers={canManageUsers}
              canMigrate={canMigrate}
              isOwner={session.user.is_owner}
              ownerMenu={session.user.is_owner || canMigrate}
            />
          }
        </nav>
        <span className="who">
          {session.user.is_owner && session.group && (
            <span className="company-pick" title="Group of companies you are working in">
              Group: {session.group.name}
            </span>
          )}
          <CompanyPicker
            companies={current.companies}
            company={current.company}
            onChoose={current.choose}
          />
          <NotificationBell />
          <a
            href={
              page === "help"
                ? "#/help"
                : `#/help/${helpTopicFor(window.location.hash)}`
            }
            className={`help-link${page === "help" ? " active" : ""}`}
            title="Help for this screen"
          >
            Help
          </a>
          <span className="avatar" aria-hidden="true">
            {session.user.name.trim().charAt(0).toUpperCase() || "?"}
          </span>
          <span className="who-name">{session.user.name}</span>
          <button className="link" onClick={signOut}>
            Sign out
          </button>
        </span>
      </header>
      <main>
        {/* A new "saved" mark (Save stays on the form, Create.tsx `closeOrStay`) opens the form afresh. */}
        <Opening key={new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("saved") ?? ""}>
          {page === "help" ? (
            <HelpPage topic={topic} />
          ) : page === "batches" && sub === "trace" && id && canSeeStock ? (
            <BatchTracePage key={id} id={id} />
          ) : page === "bins" && id && canSeeMasters ? (
            <BinContentsPage key={id} id={id} />
          ) : page === "companies" &&
            id &&
            sub === "pending-purchase-orders" &&
            canSeePurchase ? (
            <PendingPurchaseOrdersPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "accounts-payable" &&
            canSeePurchase ? (
            <PayablesPage
              key={id}
              companyId={id}
              canMail={session.permissions.includes("purchase.submit")}
              canPay={
                session.user.is_owner ||
                session.permissions.includes("accounts.create")
              }
            />
          ) : page === "companies" &&
            id &&
            sub === "pending-sales-orders" &&
            canSeeSales ? (
            <PendingSalesOrdersPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "sales-register" &&
            canSeeSales ? (
            <SalesRegisterPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "einvoice-eway-status" &&
            canSeeSales ? (
            <EinvoiceEwayStatusPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "tds-deducted-by-customers" &&
            canSeeBooks ? (
            <TdsDeductedByCustomersPage key={id} companyId={id} />          ) : page === "companies" &&
            id &&
            sub === "customers-gone-quiet" &&
            canSeeSales ? (
            <CustomersGoneQuietPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "sales-mis" &&
            canSeeSales ? (
            <SalesMisPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "payment-due-cash-inflow" &&
            canSeeSales ? (
            <PaymentDueCashInflowPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "collections" &&
            canSeeSales ? (
            <CollectionsPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "salesman-sales" &&
            canSeeSales ? (
            <SalesmanSalesPage key={id} companyId={id} />          ) : page === "companies" &&
            id &&
            sub === "order-delivery-bill-match" &&
            canSeeSales ? (
            <OrderDeliveryBillMatchPage key={id} companyId={id} />          ) : page === "companies" &&
            id &&
            sub === "sales-order-tracker" &&
            canSeeSales ? (
            <SalesOrderTrackerPage key={id} companyId={id} />          ) : page === "companies" &&
            id &&
            sub === "sales-rate-variance" &&
            canSeeSales ? (
            <SalesRateVariancePage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "sales-price-history" &&
            canSeeSales ? (
            <SalesPriceHistoryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "gross-margin" &&
            canSeeSales ? (
            <GrossMarginPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "customer-sales-summary" &&
            canSeeSales ? (
            <CustomerSalesSummaryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "item-sales-analysis" &&
            canSeeSales ? (
            <ItemSalesAnalysisPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "sales-returns-credit-notes" &&
            canSeeSales ? (
            <SalesReturnsCreditNotesPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "gstr-1" &&
            canSeeSales ? (
            <Gstr1Page
              key={id}
              companyId={id}
              canMark={session.permissions.includes("sales.submit")}
            />
          ) : page === "companies" &&
            id &&
            sub === "pending-despatch" &&
            (canSeeSales || canSeeStock) ? (
            <PendingDespatchPage
              key={id}
              companyId={id}
              canMake={session.permissions.includes("sales.create")}
            />
          ) : page === "companies" &&
            id &&
            sub === "accounts-receivable" &&
            canSeeSales ? (
            <ReceivablesPage
              key={id}
              companyId={id}
              canMail={session.permissions.includes("sales.submit")}
              canReceive={
                session.user.is_owner ||
                session.permissions.includes("accounts.create")
              }
            />
          ) : page === "companies" &&
            id &&
            sub === "gstr-2b" &&
            canSeePurchase ? (
            <Gstr2bPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "supplier-purchase-summary" &&
            canSeePurchase ? (
            <SupplierPurchaseSummaryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "order-receipt-bill-match" &&
            canSeePurchase ? (
            <ReceiptMatchPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "supplier-performance" &&
            canSeePurchase ? (
            <SupplierPerformancePage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "supplier-complaints-analysis" &&
            canSeePurchase ? (
            <SupplierComplaintsAnalysisPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-returns-debit-notes" &&
            canSeePurchase ? (
            <PurchaseReturnsDebitNotesPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "goods-due-reorder" &&
            canSeePurchase ? (
            <GoodsDueReorderPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "payment-due-cash-outflow" &&
            canSeePurchase ? (
            <PaymentDueCashOutflowPage
              key={id}
              companyId={id}
              canPay={
                session.user.is_owner ||
                session.permissions.includes("accounts.create")
              }
            />
          ) : page === "companies" &&
            id &&
            sub === "purchase-mis" &&
            canSeePurchase ? (
            <PurchaseMisPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "rate-variance" &&
            canSeePurchase ? (
            <RateVariancePage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-price-history" &&
            canSeePurchase ? (
            <PurchasePriceHistoryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "item-purchase-analysis" &&
            canSeePurchase ? (
            <ItemPurchaseAnalysisPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "form-131" &&
            (canSeePurchase || canSeeBooks) ? (
            <Form131Page key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "tds-certificates" &&
            canSeePurchase ? (
            <TdsCertificatesReportPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "tds-register" &&
            canSeePurchase ? (
            <TdsRegisterPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "reverse-charge-register" &&
            canSeePurchase ? (
            <RcmRegisterPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-register" &&
            canSeePurchase ? (
            <PurchaseRegisterPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "expenses-against-bills" &&
            canSeePurchase ? (
            <ExpensesAgainstBillsPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "procurement-tracker" &&
            canSeePurchase ? (
            <ProcurementTrackerPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "stock-summary" &&
            canSeeStock ? (
            <StockSummaryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "stock-ageing" &&
            canSeeStock ? (
            <StockAgeingPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "batch-cost" &&
            canSeeStock ? (
            <BatchCostPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "item-setup-check" &&
            canSeeStock ? (
            <ItemSetupCheckPage
              key={id}
              companyId={id}
              canEdit={session.permissions.includes("masters.edit")}
            />
          ) : page === "companies" &&
            id &&
            sub === "customer-item-stock" &&
            canSeeStock ? (
            <CustomerItemStockPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "customer-item-summary" &&
            canSeeStock ? (
            <CustomerItemSummaryPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "stock-ledger" &&
            canSeeStock ? (
            <StockLedgerPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "profit-and-loss" &&
            canSeeBooks ? (
            <ProfitAndLossPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "balance-sheet" &&
            canSeeBooks ? (
            <BalanceSheetPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "trial-balance" &&
            canSeeBooks ? (
            <TrialBalancePage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "ledger-statement" &&
            canSeeBooks ? (
            <LedgerStatementPage key={id} companyId={id} />
          ) : page === "companies" &&
            id &&
            sub === "pick-lists" &&
            (canSeeSales || session.permissions.includes("stock.view")) ? (
            <PickListsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "scan-picking" &&
            (canSeeSales || session.permissions.includes("stock.view")) ? (
            <ScanPickingPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "delivery-notes" &&
            (canSeeSales || session.permissions.includes("stock.view")) ? (
            <DeliveryNotesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "sales-invoices" &&
            canSeeSales ? (
            <SalesInvoicesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "material-requests" &&
            canSeeSales ? (
            <MaterialRequestsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "credit-notes" &&
            canSeeSales ? (
            <CreditNotesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "sales-orders" &&
            canSeeSales ? (
            <SalesOrdersPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "stock-transfers" &&
            canSeeStock ? (
            <StockTransfersPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "stock-receipts" &&
            canSeeStock ? (
            <CustomerStockPage
              key={`${id}-receipt`}
              companyId={id}
              session={session}
              kind="receipt"
            />
          ) : page === "companies" &&
            id &&
            sub === "stock-deliveries" &&
            canSeeStock ? (
            <CustomerStockPage
              key={`${id}-delivery`}
              companyId={id}
              session={session}
              kind="delivery"
            />
          ) : page === "companies" &&
            id &&
            sub === "manufacturing-orders" &&
            canSeeProduction ? (
            <ManufacturingOrdersPage
              key={id}
              companyId={id}
              session={session}
            />
          ) : page === "companies" &&
            id &&
            sub === "material-issues" &&
            canSeeProduction ? (
            <MaterialIssuesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "production-plans" &&
            canSeeProduction ? (
            <ProductionPlansPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "production-entries" &&
            canSeeProduction ? (
            <ProductionEntriesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "material-returns" &&
            canSeeProduction ? (
            <MaterialReturnsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "quality-inspections" &&
            canSeeQuality ? (
            <QualityInspectionsPage key={id} companyId={id} session={session} />
          ) : page === "companies" && id && sub === "own-use" && canSeeStock ? (
            <OwnUsePage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "erpnext-import" &&
            canMigrate &&
            session.user.is_owner ? (
            <ErpnextMonthsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "erpnext-entries" &&
            (canSeeBooks || session.user.is_owner) ? (
            <ErpnextEntriesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "opening-stock" &&
            canSeeStock ? (
            <OpeningStockPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "stock-adjustments" &&
            canSeeStock ? (
            <StockAdjustmentPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "stock-check" &&
            canSeePurchase ? (
            <StockCheckPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-orders" &&
            canSeePurchase ? (
            <PurchaseOrdersPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-invoices" &&
            canSeePurchase ? (
            <PurchaseInvoicesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "tds-check" &&
            (canSeeBooks || session.user.is_owner) ? (
            <TdsCheckPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "payments" &&
            (canSeeBooks || session.user.is_owner) ? (
            <PaymentsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "receipts" &&
            (canSeeBooks || session.user.is_owner) ? (
            <ReceiptsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "tds-payments" &&
            (canSeeBooks || session.user.is_owner) ? (
            <TdsPaymentsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "contra-entries" &&
            (canSeeBooks || session.user.is_owner) ? (
            <ContraEntriesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "journal-entries" &&
            (canSeeBooks || session.user.is_owner) ? (
            <JournalEntriesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "tds-adjustments" &&
            (canSeeBooks || session.user.is_owner) ? (
            <TdsAdjustmentsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "supplier-complaints" &&
            canSeePurchase ? (
            <SupplierComplaintsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "transaction-certificates" &&
            canSeePurchase ? (
            <TransactionCertificatesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "advance-licences" &&
            canSeePurchase ? (
            <AdvanceLicencesPage
              key={id}
              companyId={id}
              session={session}
              companyName={
                current.companies.find((c) => c.id === id)?.name ?? ""
              }
            />
          ) : page === "companies" &&
            id &&
            sub === "epcg-licences" &&
            canSeePurchase ? (
            <EpcgLicencesPage
              key={id}
              companyId={id}
              session={session}
              companyName={
                current.companies.find((c) => c.id === id)?.name ?? ""
              }
            />
          ) : page === "companies" &&
            id &&
            sub === "bills-of-entry" &&
            canSeePurchase ? (
            <BillsOfEntryPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "debit-notes" &&
            canSeePurchase ? (
            <DebitNotesPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "purchase-returns" &&
            canReceive ? (
            <PurchaseReturnsPage key={id} companyId={id} session={session} />
          ) : page === "companies" &&
            id &&
            sub === "goods-receipts" &&
            canReceive ? (
            <GoodsReceiptsPage key={id} companyId={id} session={session} />
          ) : page === "companies" && canSeeMasters ? (
            id && sub === "couriers" ? (
              <TransportersPage key={id} companyId={id} session={session} />
            ) : id && sub === "fixed-assets" ? (
              <FixedAssetsPage key={id} companyId={id} session={session} />
            ) : id && sub === "insurance" ? (
              <InsurancePage
                key={id}
                companyId={id}
                session={session}
                companyName={
                  current.companies.find((c) => c.id === id)?.name ?? ""
                }
              />
            ) : id && sub === "warehouses" ? (
              <WarehousesPage key={id} companyId={id} session={session} />
            ) : id && sub === "party-verification" && subId ? (
              <PartyReplyPage
                key={`${id}-${subId}`}
                companyId={id}
                partyId={subId}
              />
            ) : id && sub === "party-verification" ? (
              <PartyVerificationPage key={id} companyId={id} />
            ) : id && sub === "ledgers" ? (
              <LedgersPage
                key={`${id}-${subId}`}
                companyId={id}
                groupId={subId}
                session={session}
              />
            ) : id && sub === "groups" ? (
              <LedgerGroupsPage key={id} id={id} session={session} />
            ) : id ? (
              <CompanyPage key={id} id={id} session={session} tab={sub} />
            ) : (
              <CompaniesPage session={session} />
            )
          ) : page === "credit-terms" && canSeeMasters ? (
            <CreditTermsPage session={session} />
          ) : page === "price-lists" && canSeeMasters ? (
            <PriceListsPage session={session} />
          ) : page === "terms" && canSeeMasters ? (
            <TermsPage session={session} />
          ) : page === "items" && canSeeMasters ? (
            <ItemsPage session={session} company={current.company} />
          ) : page === "boms" && canSeeMasters ? (
            <BomsPage session={session} />
          ) : page === "reset" && session.user.is_owner ? (
            <DataResetPage session={session} />
          ) : page === "report-schedules" ? (
            <ReportSchedulesPage key={id ?? 0} id={id} />
          ) : page === "bill-reading" && session.user.is_owner ? (
            <BillReadingPage />
          ) : page === "quality-settings" && session.user.is_owner ? (
            <QualitySettingsPage />
          ) : page === "group-companies" &&
            session.user.is_owner &&
            current.company ? (
            <GroupCompaniesPage
              key={current.company.id}
              companyId={current.company.id}
              companyName={current.company.name}
            />
          ) : page === "gst-portal" &&
            session.user.is_owner &&
            current.company ? (
            <GstPortalPage
              key={current.company.id}
              companyId={current.company.id}
              companyName={current.company.name}
            />
          ) : page === "migration" && canMigrate ? (
            <MigrationToolsPage session={session} />
          ) : page === "request-addition" && canSeeMasters ? (
            <RequestAdditionPage />
          ) : page === "countries" && canSeeMasters ? (
            <CountriesPage session={session} />
          ) : page === "ports" && canSeeMasters ? (
            <PortsPage session={session} />
          ) : page === "export-declarations" && canSeeMasters ? (
            <ExportDeclarationsPage session={session} />
          ) : page === "pin-codes" && canSeeMasters ? (
            <PinCodesPage session={session} />
          ) : page === "hsn" && canSeeMasters ? (
            <HsnPage session={session} />
          ) : page === "batches" && canSeeMasters ? (
            <BatchesPage session={session} />
          ) : page === "reminder-schedule" && canSeeMasters ? (
            <ReminderSchedulePage session={session} />
          ) : page === "collection-schedule" && canSeeMasters ? (
            <CollectionSchedulePage session={session} companyId={current.company?.id} />
          ) : page === "mail-templates" && canSeeMasters ? (
            <MailTemplatesPage session={session} />
          ) : page === "brands" && canSeeMasters ? (
            <BrandsPage session={session} />
          ) : (page === "origins" || page === "certifications" || page === "certification-bodies") && canSeeMasters ? (
            <NameListPage session={session} page={page} />
          ) : page === "quality-check-lists" && canSeeMasters ? (
            <QualityCheckListsPage session={session} />
          ) : page === "sales-people" && canSeeMasters ? (
            <SalesPeoplePage session={session} />
          ) : page === "contacts" && canSeeMasters ? (
            <ContactsPage session={session} />
          ) : page === "item-groups" && canSeeMasters ? (
            <ItemGroupsPage session={session} />
          ) : page === "units" && canSeeMasters ? (
            <UnitsPage session={session} />
          ) : page === "users" && canManageUsers ? (
            <UsersPage session={session} />
          ) : page === "roles" && canManageUsers ? (
            <RolesPage session={session} />
          ) : (
            <Dashboard session={session} company={current.company} />
          )}
        </Opening>
      </main>
    </>
  );
}
