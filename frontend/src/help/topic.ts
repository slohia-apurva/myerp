/** Which manual chapter goes with the screen that is open. Its own small file so
 * the top menu's Help link does not pull the whole manual (249 KB) into the first
 * download; the Help screen itself comes when it is opened (2026-11-25). */
/** The manual chapter for the screen at this hash, for the Help link. */
export function helpTopicFor(hash: string): string {
  const [page, id, sub] = hash.replace(/^#\/?/, "").split("?")[0].split("/");
  if (page === "batches" && sub === "trace") return "batch-trace";
  if (page === "users" || page === "roles" || page === "credit-terms" || page === "price-lists" || page === "terms" || page === "mail-templates" || page === "reminder-schedule" || page === "collection-schedule" || page === "units" || page === "item-groups" || page === "brands" || page === "sales-people" || page === "contacts" || page === "batches" || page === "items" || page === "boms" || page === "hsn" || page === "reset" || page === "bill-reading" || page === "gst-portal" || page === "group-companies" || page === "migration" || page === "central")
    return page;
  if (page === "origins" || page === "certifications" || page === "certification-bodies") return "origins-certifications";
  if (page === "report-schedules") return "report-schedules";
  if (page === "quality-check-lists" || page === "quality-settings") return "quality-check-lists";
  if (page === "request-addition") return "hsn";
  if (page === "bins") return "goods-receipts";
  if (page === "countries" || page === "pin-codes") return "places";
  if (page === "ports") return "export-masters";
  if (page === "export-declarations") return "export-declarations";
  if (page !== "companies") return "start";
  if (!id) return "companies";
  if (sub === "ledgers") return "ledgers";
  if (sub === "party-verification") return "party-verification";
  if (sub === "groups") return "ledger-groups";
  if (sub === "shipments") return "sales-invoices";
  if (sub === "purchase-orders") return "purchase-orders";
  if (sub === "stock-check") return "stock-check";
  if (sub === "stock-transfers") return "stock-transfers";
  if (sub === "stock-receipts" || sub === "stock-deliveries") return "customer-stock";
  if (sub === "own-use") return "own-use";
  if (sub === "quality-inspections") return "quality-inspections";
  if (sub === "opening-stock") return "opening-stock";
  if (sub === "stock-adjustments") return "stock-adjustment";
  if (sub === "erpnext-entries" || sub === "erpnext-import") return "erpnext-entries";
  if (sub === "manufacturing-orders") return "manufacturing-orders";
  if (sub === "material-issues") return "material-issues";
  if (sub === "material-returns") return "material-returns";
  if (sub === "production-entries") return "production-entries";
  if (sub === "production-plans") return "production-plans";
  if (sub === "sales-orders") return "sales-orders";
  if (sub === "pick-lists") return "pick-lists";
  if (sub === "scan-picking") return "scan-picking";
  if (sub === "delivery-notes") return "delivery-notes";
  if (sub === "sales-invoices") return "sales-invoices";
  if (sub === "credit-notes") return "credit-notes";
  if (sub === "material-requests") return "material-requests";
  if (sub === "goods-receipts") return "goods-receipts";
  if (sub === "purchase-invoices") return "purchase-invoices";
  if (sub === "purchase-returns") return "purchase-returns";
  if (sub === "debit-notes") return "debit-notes";
  if (sub === "bills-of-entry") return "bills-of-entry";
  if (sub === "advance-licences") return "advance-licences";
  if (sub === "epcg-licences") return "epcg-licences";
  if (sub === "supplier-complaints") return "supplier-complaints";
  if (sub === "transaction-certificates") return "transaction-certificates";
  if (sub === "tds-check" || sub === "tds-adjustments") return "tds-check";
  if (sub === "tds-payments") return "tds-payments";
  if (sub === "form-131") return "form-131";
  if (sub === "payments") return "payments";
  if (sub === "receipts") return "receipts";
  if (sub === "contra-entries") return "contra-entries";
  if (sub === "journal-entries") return "journal-entries";
  if (sub === "collections") return "collections";
  if (sub === "couriers") return "transporters";
  if (sub === "insurance") return "insurance-policies";
  if (sub === "fixed-assets") return "fixed-assets";
  if (sub === "years") return "fiscal-years";
  if (sub === "warehouses") return "warehouses";
  if (sub === "stock-summary" || sub === "stock-ledger" || sub === "batch-cost" || sub === "stock-ageing" || sub === "item-setup-check" || sub === "customer-item-stock" || sub === "customer-item-summary") return "stock-reports";
  if (sub === "trial-balance" || sub === "ledger-statement" || sub === "balance-sheet" || sub === "profit-and-loss") return "accounts-reports";
  if (sub === "pending-purchase-orders" || sub === "procurement-tracker" || sub === "purchase-register" || sub === "expenses-against-bills" || sub === "gstr-2b" || sub === "tds-register" || sub === "tds-certificates" || sub === "item-purchase-analysis" || sub === "supplier-purchase-summary" || sub === "rate-variance" || sub === "purchase-price-history" || sub === "order-receipt-bill-match" || sub === "supplier-performance" || sub === "supplier-complaints-analysis" || sub === "purchase-returns-debit-notes" || sub === "goods-due-reorder" || sub === "payment-due-cash-outflow" || sub === "purchase-mis" || sub === "reverse-charge-register" || sub === "accounts-payable") return "purchase-reports";
  if (sub === "accounts-receivable" || sub === "pending-sales-orders" || sub === "pending-despatch" || sub === "sales-register" || sub === "gstr-1" || sub === "sales-returns-credit-notes" || sub === "item-sales-analysis" || sub === "customer-sales-summary" || sub === "gross-margin" || sub === "sales-price-history" || sub === "sales-rate-variance" || sub === "sales-order-tracker" || sub === "order-delivery-bill-match" || sub === "salesman-sales" || sub === "payment-due-cash-inflow" || sub === "einvoice-eway-status" || sub === "customers-gone-quiet" || sub === "tds-deducted-by-customers" || sub === "sales-mis") return "sales-reports";
  if (sub === "numbering") return "numbering";
  if (sub === "branches" || sub === "certificates" || sub === "modules") return sub;
  return "companies";
}
