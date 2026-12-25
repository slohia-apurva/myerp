import { Combobox } from "./Combobox";
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { useReturns } from "./Refresh";
import type { Company } from "./Companies";

const KEY = "myerp.masters.company";

/** Sent on `window` when a company is added or changed, so the picker at the
 * top right reads its list again without a page reload. */
export const COMPANIES_CHANGED = "myerp:companies-changed";

/** The company last worked in (the picker at the top right), if any. */
export function remembered(): number | null {
  try {
    return Number(localStorage.getItem(KEY)) || null;
  } catch {
    return null;
  }
}

function remember(id: number) {
  try {
    localStorage.setItem(KEY, String(id));
  } catch {
    // Private window or blocked storage: the menu just uses the first company.
  }
}

/** The company being worked in: the one on screen, else the last one
 * picked, else the first. Shown at the top right of every screen. */
export function useCurrentCompany(
  routeCompany: number | undefined,
  canSeeMasters: boolean,
) {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [chosen, setChosen] = useState<number | null>(remembered);
  // Read again when a company is saved here or the person comes back to the
  // tab, so a company added after the page opened shows in the picker.
  const returns = useReturns();
  const [changed, setChanged] = useState(0);
  useEffect(() => {
    const bump = () => setChanged((n) => n + 1);
    window.addEventListener(COMPANIES_CHANGED, bump);
    return () => window.removeEventListener(COMPANIES_CHANGED, bump);
  }, []);
  useEffect(() => {
    if (canSeeMasters) api<Company[]>("v1/companies/").then(setCompanies);
  }, [canSeeMasters, returns, changed]);
  useEffect(() => {
    if (routeCompany) {
      setChosen(routeCompany);
      remember(routeCompany);
    }
  }, [routeCompany]);
  const company = companies.find((c) => c.id === chosen) ?? companies[0];
  const choose = (id: number) => {
    setChosen(id);
    remember(id);
    // On a company's screen, open the same screen for the company picked.
    const parts = window.location.hash.replace(/^#\/?/, "").split("/");
    if (parts[0] === "companies" && parts[1]) {
      const sub = parts[2] ?? ""; // a ledger group filter belongs to the old company, so drop it
      window.location.hash = `#/companies/${id}${sub ? `/${sub}` : ""}`;
    }
  };
  return { companies, company, choose };
}

/** The company picker at the top right. */
export function CompanyPicker(props: {
  companies: Company[];
  company?: Company;
  onChoose: (id: number) => void;
}) {
  if (!props.company) return null;
  if (props.companies.length < 2)
    return (
      <span className="company-pick" title="Company">
        {props.company.name}
      </span>
    );
  return (
    <label className="company-pick" title="Company you are working in">
      <span className="sr-only">Company</span>
      <Combobox
        value={String(props.company.id)}
        onChange={(v) => props.onChoose(Number(v))}
        options={props.companies.map((c) => ({
          value: String(c.id),
          label: c.name,
        }))}
      />
    </label>
  );
}

type MenuItem = [label: string, href: string, show: boolean];

/** A dropdown in the top menu: a label and a list of links. */
function DropMenu(props: {
  label: string;
  active: boolean;
  items: MenuItem[];
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (
        e instanceof KeyboardEvent
          ? e.key === "Escape"
          : !box.current?.contains(e.target as Node)
      )
        setOpen(false);
    };
    const shut = () => setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    window.addEventListener("hashchange", shut);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
      window.removeEventListener("hashchange", shut);
    };
  }, [open]);

  return (
    <div className={`menu${props.active ? " active" : ""}`} ref={box}>
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {props.label} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="menu-panel" role="menu">
          {props.items
            .filter(([, , show]) => show)
            .map(([label, href]) => (
              <a
                key={label}
                role="menuitem"
                href={href}
                onClick={() => setOpen(false)}
              >
                {label}
              </a>
            ))}
        </div>
      )}
    </div>
  );
}

/** "Masters" in the top menu: the master lists. Company-wise masters open for
 * the company picked at the top right. */
export function MastersMenu(props: {
  active: boolean;
  company?: Company;
  canSeeMasters: boolean;
  canSeePurchase?: boolean;
}) {
  const company = props.company;
  const see = props.canSeeMasters;
  const own = see && !!company; // company-wise masters need a company picked
  const at = (path: string) =>
    company ? `#/companies/${company.id}/${path}` : "";
  // Grouped so the list stays short (Sidharth, 2026-11-28, preview mockups/masters-menu);
  // each group opens its own list to the right, as Reports and Entry do.
  const groups: [string, [string, string, boolean][]][] = [
    [
      "Accounts",
      [
        ["Ledger groups", at("groups"), own],
        ["Ledgers", at("ledgers"), own],
        ["Contacts", "#/contacts", see],
        ["Party verification", at("party-verification"), own],
        ["Insurance policies", at("insurance"), own],
        [
          "Fixed assets",
          at("fixed-assets"),
          own && !!company?.modules.includes("fixed_assets"),
        ],
      ],
    ],
    [
      "Items & Stock",
      [
        ["Item groups", "#/item-groups", see],
        ["Items", "#/items", see],
        ["Brands", "#/brands", see],
        ["Origins", "#/origins", see],
        ["Certifications", "#/certifications", see],
        ["Certification Bodies", "#/certification-bodies", see],
        ["Units", "#/units", see],
        ["Batches", "#/batches", see],
        ["Quality check lists", "#/quality-check-lists", see],
        ["BOMs", "#/boms", see && !!company?.modules.includes("production")],
        ["Warehouses", at("warehouses"), own],
      ],
    ],
    [
      "Pricing & Terms",
      [
        ["Price lists", "#/price-lists", see],
        ["Credit terms", "#/credit-terms", see],
        ["Terms and conditions", "#/terms", see],
      ],
    ],
    [
      "People & Transport",
      [
        ["People", "#/sales-people", see],
        [
          "Transporters",
          at("couriers"),
          see && !!company?.modules.includes("sales"),
        ],
      ],
    ],
    [
      "Mail",
      [
        ["Mail templates", "#/mail-templates", see],
        ["Reminder schedule", "#/reminder-schedule", see],
        ["Collection schedule", "#/collection-schedule", see],
      ],
    ],
    [
      "GST & Places",
      [
        ["HSN codes", "#/hsn", see],
        ["Countries", "#/countries", see],
        ["PIN codes", "#/pin-codes", see],
      ],
    ],
    // Import and export licences (Sidharth, 2026-12-08), moved here from Entry › Purchase.
    // Seen by those who see purchases; only an Owner adds or changes a licence.
    [
      "ImExp",
      [
        [
          "Advance Licences",
          at("advance-licences"),
          own && !!props.canSeePurchase,
        ],
        ["EPCG Licences", at("epcg-licences"), own && !!props.canSeePurchase],
        ["Export Declarations", "#/export-declarations", see],
        ["Ports", "#/ports", see],
      ],
    ],
  ];
  return <SubMenus label="Masters" active={props.active} groups={groups} />;
}

/** "Reports" in the top menu (Sidharth, 2026-11-18): reports read straight from the
 * stock ledger and the books, for the company picked at the top right. */
export function ReportsMenu(props: {
  active: boolean;
  company: Company;
  stock: boolean;
  books: boolean;
  purchase?: boolean;
  sales?: boolean;
}) {
  const id = props.company.id;
  // Related reports sit in their own list to the right (Sidharth, 2026-11-27, preview
  // mockups/purchase-reports/4), as "Entry" does.
  const groups: MenuGroup[] = [
    [
      "Stock",
      [
        ["Stock Summary", `#/companies/${id}/stock-summary`, props.stock],
        ["Stock Ledger", `#/companies/${id}/stock-ledger`, props.stock],
        ["Stock Ageing", `#/companies/${id}/stock-ageing`, props.stock],
        ["Batch Cost", `#/companies/${id}/batch-cost`, props.stock],
        ["Item Setup Check", `#/companies/${id}/item-setup-check`, props.stock],
        [
          "Customer Item Stock Report",
          `#/companies/${id}/customer-item-stock`,
          props.stock,
        ],
        [
          "Customer Item Summary",
          `#/companies/${id}/customer-item-summary`,
          props.stock,
        ],
        // Opens Batches, where "Trace" on a batch opens its Batch Trace (Sidharth, 2026-11-26).
        ["Batch Traceability", "#/batches", props.stock],
      ],
    ],
    [
      "Purchase",
      // Grouped, each group opening its own list (Sidharth, 2026-12-06, preview
      // mockups/purchase-reports-menu/1-2).
      [
        [
          "Orders and Receipts",
          [
            [
              "Pending Purchase Orders",
              `#/companies/${id}/pending-purchase-orders`,
              !!props.purchase,
            ],
            [
              "Procurement Tracker",
              `#/companies/${id}/procurement-tracker`,
              !!props.purchase,
            ],
            [
              "Goods Due and Reorder",
              `#/companies/${id}/goods-due-reorder`,
              !!props.purchase,
            ],
            [
              "Order, Receipt and Bill Match",
              `#/companies/${id}/order-receipt-bill-match`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "Registers",
          [
            [
              "Purchase Register",
              `#/companies/${id}/purchase-register`,
              !!props.purchase,
            ],
            [
              "Purchase Returns and Debit Notes",
              `#/companies/${id}/purchase-returns-debit-notes`,
              !!props.purchase,
            ],
            [
              "Expenses Against Bills",
              `#/companies/${id}/expenses-against-bills`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "Item-wise",
          [
            [
              "Item-wise Purchase Analysis",
              `#/companies/${id}/item-purchase-analysis`,
              !!props.purchase,
            ],
            [
              "Purchase Price History",
              `#/companies/${id}/purchase-price-history`,
              !!props.purchase,
            ],
            [
              "Rate Variance",
              `#/companies/${id}/rate-variance`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "Supplier-wise",
          [
            [
              "Supplier-wise Purchase Summary",
              `#/companies/${id}/supplier-purchase-summary`,
              !!props.purchase,
            ],
            [
              "Supplier Performance",
              `#/companies/${id}/supplier-performance`,
              !!props.purchase,
            ],
            [
              "Supplier Complaints",
              `#/companies/${id}/supplier-complaints-analysis`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "Payables",
          [
            [
              "Accounts Payable",
              `#/companies/${id}/accounts-payable`,
              !!props.purchase,
            ],
            [
              "Payment Due and Cash Outflow",
              `#/companies/${id}/payment-due-cash-outflow`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "GST and TDS",
          [
            [
              "GSTR-2B Reconciliation",
              `#/companies/${id}/gstr-2b`,
              !!props.purchase,
            ],
            [
              "Reverse Charge Register",
              `#/companies/${id}/reverse-charge-register`,
              !!props.purchase,
            ],
            [
              "TDS Register",
              `#/companies/${id}/tds-register`,
              !!props.purchase,
            ],
            [
              "Lower TDS Certificates",
              `#/companies/${id}/tds-certificates`,
              !!props.purchase,
            ],
            [
              "Form 131 Certificates",
              `#/companies/${id}/form-131`,
              !!props.purchase,
            ],
          ],
        ],
        // A blank link is shown greyed, as coming next.
        [
          "MIS",
          [
            [
              "Purchase MIS",
              `#/companies/${id}/purchase-mis`,
              !!props.purchase,
            ],
          ],
        ],
      ],
    ],
    [
      "Sales",
      // Grouped as Purchase is (Sidharth, 2026-12-15, preview
      // mockups/sales-reports-menu/1); a blank link is shown greyed, as coming next.
      [
        [
          "Orders and Despatch",
          [
            [
              "Pending Sales Orders",
              `#/companies/${id}/pending-sales-orders`,
              !!props.sales,
            ],
            [
              "Pending Despatch",
              `#/companies/${id}/pending-despatch`,
              !!props.sales || !!props.stock,
            ],
            [
              "Sales Order Tracker",
              `#/companies/${id}/sales-order-tracker`,
              !!props.sales,
            ],
            [
              "Order, Delivery and Bill Match",
              `#/companies/${id}/order-delivery-bill-match`,
              !!props.sales,
            ],
          ],
        ],
        [
          "Registers",
          [
            [
              "Sales Register",
              `#/companies/${id}/sales-register`,
              !!props.sales,
            ],
            [
              "Sales Returns and Credit Notes",
              `#/companies/${id}/sales-returns-credit-notes`,
              !!props.sales,
            ],
            // The same report, purchase and sales bills together (Reports › Purchase).
            [
              "Expenses Against Bills",
              `#/companies/${id}/expenses-against-bills`,
              !!props.purchase,
            ],
          ],
        ],
        [
          "Item-wise",
          [
            [
              "Item-wise Sales Analysis",
              `#/companies/${id}/item-sales-analysis`,
              !!props.sales,
            ],
            // Shows costs: Owner and Accounts only (the server refuses others too).
            [
              "Gross Margin",
              `#/companies/${id}/gross-margin`,
              !!props.sales && !!props.books,
            ],
            [
              "Sales Price History",
              `#/companies/${id}/sales-price-history`,
              !!props.sales,
            ],
            [
              "Rate Variance",
              `#/companies/${id}/sales-rate-variance`,
              !!props.sales,
            ],
          ],
        ],
        [
          "Customer-wise",
          [
            [
              "Customer-wise Sales Summary",
              `#/companies/${id}/customer-sales-summary`,
              !!props.sales,
            ],
            [
              "Customers Gone Quiet",
              `#/companies/${id}/customers-gone-quiet`,
              !!props.sales,
            ],
          ],
        ],
        [
          "Salesman-wise",
          [
            [
              "Salesman-wise Sales and Commission",
              `#/companies/${id}/salesman-sales`,
              !!props.sales,
            ],
          ],
        ],
        [
          "Receivables",
          [
            [
              "Accounts Receivable",
              `#/companies/${id}/accounts-receivable`,
              !!props.sales,
            ],
            [
              "Payment Due and Cash Inflow",
              `#/companies/${id}/payment-due-cash-inflow`,
              !!props.sales,
            ],
          ],
        ],
        [
          "GST and E-invoice",
          [
            [
              "GSTR-1 Return",
              `#/companies/${id}/gstr-1`,
              !!props.sales,
            ],
            [
              "E-invoice and E-way Bill Status",
              `#/companies/${id}/einvoice-eway-status`,
              !!props.sales,
            ],
            [
              "TDS Deducted by Customers",
              `#/companies/${id}/tds-deducted-by-customers`,
              !!props.sales,
            ],
          ],
        ],
        ["MIS", [["Sales MIS", `#/companies/${id}/sales-mis`, !!props.sales]]],
      ],
    ],
    [
      "Accounting",
      [
        [
          "Profit and Loss Account",
          `#/companies/${id}/profit-and-loss`,
          props.books,
        ],
        ["Balance Sheet", `#/companies/${id}/balance-sheet`, props.books],
        ["Trial Balance", `#/companies/${id}/trial-balance`, props.books],
        ["Ledger Statement", `#/companies/${id}/ledger-statement`, props.books],
      ],
    ],
  ];
  return <SubMenus label="Reports" active={props.active} groups={groups} />;
}

type MenuLink = [string, string, boolean];
type MenuGroup = [string, (MenuLink | MenuGroup)[]];
const isGroup = (x: MenuLink | MenuGroup): x is MenuGroup =>
  Array.isArray(x[1]);

/** The links and groups the person may open; a group with none is left out. */
function allowed(items: (MenuLink | MenuGroup)[]): (MenuLink | MenuGroup)[] {
  return items
    .map((x) => (isGroup(x) ? ([x[0], allowed(x[1])] as MenuGroup) : x))
    .filter((x) => (isGroup(x) ? x[1].length > 0 : x[2]));
}

/** A top-menu button whose list holds groups ("Stock ▸"); each opens its own list to the right
 * on hover, or on a click for touch screens, and a group may hold groups of its own
 * ("Purchase ▸ Item-wise ▸"). Groups with nothing the person may open are left out. */
function SubMenus(props: {
  label: string;
  active: boolean;
  groups: MenuGroup[];
}) {
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (
        e instanceof KeyboardEvent
          ? e.key === "Escape"
          : !box.current?.contains(e.target as Node)
      )
        setOpen(false);
    };
    const shut = () => setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    window.addEventListener("hashchange", shut);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
      window.removeEventListener("hashchange", shut);
    };
  }, [open]);
  const [inner, setInner] = useState("");
  const groups = allowed(props.groups) as MenuGroup[];
  return (
    <div className={`menu${props.active ? " active" : ""}`} ref={box}>
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          setSub("");
        }}
      >
        {props.label} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="menu-panel" role="menu">
          {groups.map(([name, links]) => (
            <div
              key={name}
              className={`menu-sub${sub === name ? " open" : ""}`}
            >
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === name}
                onClick={() => {
                  setSub(sub === name ? "" : name);
                  setInner("");
                }}
              >
                {name} <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label={name}>
                {links.map((x) =>
                  isGroup(x) ? (
                    <div
                      key={x[0]}
                      className={`menu-sub${inner === x[0] ? " open" : ""}`}
                    >
                      <button
                        type="button"
                        aria-haspopup="true"
                        aria-expanded={inner === x[0]}
                        onClick={() => setInner(inner === x[0] ? "" : x[0])}
                      >
                        {x[0]} <span aria-hidden="true">▸</span>
                      </button>
                      <div
                        className="menu-flyout"
                        role="menu"
                        aria-label={x[0]}
                      >
                        {(x[1] as MenuLink[]).map(([label, href]) =>
                          href ? (
                            <a
                              key={label}
                              role="menuitem"
                              href={href}
                              onClick={() => setOpen(false)}
                            >
                              {label}
                            </a>
                          ) : (
                            <span key={label} className="soon">
                              {label} (coming next)
                            </span>
                          ),
                        )}
                      </div>
                    </div>
                  ) : x[1] ? (
                    <a
                      key={x[0]}
                      role="menuitem"
                      href={x[1]}
                      onClick={() => setOpen(false)}
                    >
                      {x[0]}
                    </a>
                  ) : (
                    <span key={x[0]} className="soon">
                      {x[0]} (coming next)
                    </span>
                  ),
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** "Admin" in the top menu, for Owners only: companies, users and roles. */
export function AdminMenu(props: {
  active: boolean;
  canSeeMasters: boolean;
  canManageUsers: boolean;
  canMigrate: boolean;
  isOwner: boolean;
  ownerMenu?: boolean;
}) {
  return (
    <DropMenu
      label="Admin"
      active={props.active}
      items={[
        ["Company", "#/companies", props.canSeeMasters && !!props.ownerMenu],
        ["Users", "#/users", props.canManageUsers && !!props.ownerMenu],
        ["User roles", "#/roles", props.canManageUsers && !!props.ownerMenu],
        ["Bill Reading", "#/bill-reading", props.isOwner],
        ["Quality Settings", "#/quality-settings", props.isOwner],
        ["GST Portal Access", "#/gst-portal", props.isOwner],
        ["Group Companies", "#/group-companies", props.isOwner],
        ["Migration Tools", "#/migration", props.canMigrate],
        ["Reset data", "#/reset", props.isOwner],
        // Everyone may mail reports on a schedule; Owners see every schedule (Sidharth, 2026-12-06).
        ["Report Schedules", "#/report-schedules", true],
      ]}
    />
  );
}

/** "Entry" in the top menu: the entry screens, grouped. "Purchase ▸" opens its own list
 * to the right on hover (or on a click, for touch screens). Purchase
 * Invoice and Purchase Return are shown as coming next until they are built. */
export function EntryMenu(props: {
  active: boolean;
  company: Company;
  orders: boolean;
  tds?: boolean;
  purchase?: boolean;
  sales?: boolean;
  stock?: boolean;
  production?: boolean;
  quality?: boolean;
  owner?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (
        e instanceof KeyboardEvent
          ? e.key === "Escape"
          : !box.current?.contains(e.target as Node)
      )
        setOpen(false);
    };
    const shut = () => setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    window.addEventListener("hashchange", shut);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
      window.removeEventListener("hashchange", shut);
    };
  }, [open]);
  const id = props.company.id;
  return (
    <div className={`menu${props.active ? " active" : ""}`} ref={box}>
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          setSub("");
        }}
      >
        Entry <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="menu-panel" role="menu">
          {props.sales && (
            <div className={`menu-sub${sub === "sales" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "sales"}
                onClick={() => setSub(sub === "sales" ? "" : "sales")}
              >
                Sales <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Sales">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/sales-orders`}
                  onClick={() => setOpen(false)}
                >
                  Sales Order
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/pick-lists`}
                  onClick={() => setOpen(false)}
                >
                  Pick List
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/scan-picking`}
                  onClick={() => setOpen(false)}
                >
                  Scan Picking
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/sales-invoices`}
                  onClick={() => setOpen(false)}
                >
                  Sales Invoice
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/credit-notes`}
                  onClick={() => setOpen(false)}
                >
                  Credit Note
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/material-requests`}
                  onClick={() => setOpen(false)}
                >
                  Material Request to Customer
                </a>
              </div>
            </div>
          )}
          {props.stock && (
            <div className={`menu-sub${sub === "stock" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "stock"}
                onClick={() => setSub(sub === "stock" ? "" : "stock")}
              >
                Stock <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Stock">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/stock-transfers`}
                  onClick={() => setOpen(false)}
                >
                  Stock Transfer
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/stock-receipts`}
                  onClick={() => setOpen(false)}
                >
                  Stock Receipt
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/stock-deliveries`}
                  onClick={() => setOpen(false)}
                >
                  Stock Delivery
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/own-use`}
                  onClick={() => setOpen(false)}
                >
                  Own Use
                </a>
                {/* Owner only (Sidharth, 2026-12-01: critical entries with admin only). */}
                {props.owner && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/opening-stock`}
                    onClick={() => setOpen(false)}
                  >
                    Opening Stock
                  </a>
                )}
                {props.owner && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/stock-adjustments`}
                    onClick={() => setOpen(false)}
                  >
                    Stock Adjustment
                  </a>
                )}
              </div>
            </div>
          )}
          {props.production && (
            <div className={`menu-sub${sub === "production" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "production"}
                onClick={() => setSub(sub === "production" ? "" : "production")}
              >
                Production <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Production">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/manufacturing-orders`}
                  onClick={() => setOpen(false)}
                >
                  Manufacturing Order
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/material-issues`}
                  onClick={() => setOpen(false)}
                >
                  Material Issue
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/material-returns`}
                  onClick={() => setOpen(false)}
                >
                  Material Return
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/production-entries`}
                  onClick={() => setOpen(false)}
                >
                  Production Entry
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/production-plans`}
                  onClick={() => setOpen(false)}
                >
                  Production Plan
                </a>
              </div>
            </div>
          )}
          {props.quality && (
            <div className={`menu-sub${sub === "quality" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "quality"}
                onClick={() => setSub(sub === "quality" ? "" : "quality")}
              >
                Quality <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Quality">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/quality-inspections`}
                  onClick={() => setOpen(false)}
                >
                  Quality Inspection
                </a>
              </div>
            </div>
          )}
          {props.purchase !== false && props.orders && (
            <div className={`menu-sub${sub === "planning" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "planning"}
                onClick={() => setSub(sub === "planning" ? "" : "planning")}
              >
                Planning <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Planning">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/stock-check`}
                  onClick={() => setOpen(false)}
                >
                  Stock Check
                </a>
              </div>
            </div>
          )}
          {props.purchase !== false && (
            <div className={`menu-sub${sub === "purchase" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "purchase"}
                onClick={() => setSub(sub === "purchase" ? "" : "purchase")}
              >
                Purchase <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Purchase">
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/purchase-orders`}
                    onClick={() => setOpen(false)}
                  >
                    Purchase Order
                  </a>
                )}
                <a
                  role="menuitem"
                  href={`#/companies/${id}/goods-receipts`}
                  onClick={() => setOpen(false)}
                >
                  Goods Receipt
                </a>
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/purchase-invoices`}
                    onClick={() => setOpen(false)}
                  >
                    Purchase Invoice
                  </a>
                )}
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/bills-of-entry`}
                    onClick={() => setOpen(false)}
                  >
                    Bill of Entry
                  </a>
                )}
                <a
                  role="menuitem"
                  href={`#/companies/${id}/purchase-returns`}
                  onClick={() => setOpen(false)}
                >
                  Purchase Return
                </a>
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/debit-notes`}
                    onClick={() => setOpen(false)}
                  >
                    Debit Note
                  </a>
                )}
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/supplier-complaints`}
                    onClick={() => setOpen(false)}
                  >
                    Supplier Complaints
                  </a>
                )}
                {props.orders && (
                  <a
                    role="menuitem"
                    href={`#/companies/${id}/transaction-certificates`}
                    onClick={() => setOpen(false)}
                  >
                    Transaction Certificates
                  </a>
                )}
              </div>
            </div>
          )}
          {props.tds && (
            <div className={`menu-sub${sub === "accounts" ? " open" : ""}`}>
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={sub === "accounts"}
                onClick={() => setSub(sub === "accounts" ? "" : "accounts")}
              >
                Accounts <span aria-hidden="true">▸</span>
              </button>
              <div className="menu-flyout" role="menu" aria-label="Accounts">
                <a
                  role="menuitem"
                  href={`#/companies/${id}/payments`}
                  onClick={() => setOpen(false)}
                >
                  Payment
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/receipts`}
                  onClick={() => setOpen(false)}
                >
                  Receipt
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/contra-entries`}
                  onClick={() => setOpen(false)}
                >
                  Contra Entry
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/journal-entries`}
                  onClick={() => setOpen(false)}
                >
                  Journal Entry
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/collections`}
                  onClick={() => setOpen(false)}
                >
                  Collections
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/tds-check`}
                  onClick={() => setOpen(false)}
                >
                  TDS Check
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/tds-adjustments`}
                  onClick={() => setOpen(false)}
                >
                  TDS Adjustment
                </a>
                <a
                  role="menuitem"
                  href={`#/companies/${id}/tds-payments`}
                  onClick={() => setOpen(false)}
                >
                  TDS Payment
                </a>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
