import { TdsSectionPicker, useTdsSections } from "./Tds";
import { FormEvent, KeyboardEvent, useCallback, useEffect, useMemo, useState } from "react";
import { ErrorNote, type FieldPlace, SaveErrorPopup, useOpenParam } from "./ErrorNote";
import { ApiError, api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { PageHeader, RequiredNote, Section } from "./Brand";
import { exportSearch, useExchange } from "./Exchange";
import { Combobox } from "./Combobox";
import { HsnDescription, HsnPicker } from "./Hsn";
import { RequestAdditionLink } from "./RequestAddition";
import { useBrands } from "./Brands";
import { useNamedList } from "./NameList";
import { announceCreated, announceSaved, closeOrStay, closeThisTab, creatable, partyCreatable, SaveButtons, withSavedNote, useCreated, useNewName } from "./Create";
import { groupPaths, useItemGroups } from "./ItemGroups";
import { InUseNote, isLocked, Locked, type LockInfo } from "./Lock";
import { Fold, hashParam, openNewTab, useFoldTop, openTab, SidePanel, SideRows } from "./Master";
import { ItemBoms } from "./Boms";
import { labelFor, unitLabel, useUnits, type Unit } from "./Units";
import { longDate, type Company } from "./Companies";
import { ItemInventory, ItemStockBox, openItemStock, qty, useItemStock } from "./Reports";
import { PriceTable, priceBody, rowFromServer, type PriceRow } from "./PriceLines";
import { ColumnSearch } from "./ColumnSearch";
import { accountsSummary, ItemAccountsEditor, saveItemAccounts, useItemAccounts, type ItemAccount } from "./ItemAccounts";
import { useOnReturn, useReturns } from "./Refresh";
import { useColumns } from "./Columns";
import { Pager, ShowInactive, useShowInactive, type Paged } from "./Pager";
import { useKept } from "./Keep";
import { useItemSearch } from "./ItemSearch";
import { checkListOptions, useCheckLists } from "./QualityCheckLists";
import { Connections } from "./Connections";
import { ShareWith } from "./ShareWith";
import { STOCK_COST } from "./StockCost";
import { setupFixHref, type SetupFix } from "./SetupFix";
import { FoldAll, FoldAllBoxes, useSectionsOpen } from "./FoldAll";
import { Hint } from "./Hint";

/** Items: one catalogue for every company in the group, each item with its chain of units. */
export type ItemUnit = {
  unit: number;
  unit_name: string;
  contains_qty: string | null;
  contains_unit: number | null;
  contains_unit_name: string | null;
  factor: string;
  length_cm: string | null;
  breadth_cm: string | null;
  height_cm: string | null;
  net_kg: string | null;
  gross_kg: string | null;
  volume_m3: string | null;
  barcode: string;
  whole_numbers: boolean;
  used_for: string[];
};
export type Item = {
  id: number;
  item_number: string;
  name: string;
  item_type: string;
  stock_unit: number;
  stock_unit_name: string;
  hsn: string;
  /** Goods code for the challan and e-way bill, on a service that keeps stock (job work). */
  delivery_hsn?: string;
  /** The goods' name on the challan and e-way bill (job work); blank: the item name. */
  delivery_description?: string;
  item_group: number | null;
  item_group_name: string | null;
  brand: number | null;
  brand_name: string | null;
  /** Where the goods come from (Masters › Origins), and the certifications ticked (Sidharth, 2026-12-24). */
  origin?: number | null;
  origin_name?: string | null;
  certifications?: number[];
  certification_names?: string[];
  sales_description: string;
  /** The customs wording on export documents; blank prints the sales name (Sidharth, 2026-12-17). */
  export_description?: string;
  sales_unit: number | null;
  sales_unit_name: string | null;
  purchase_description: string;
  purchase_unit: number | null;
  purchase_unit_name: string | null;
  mrp: string | null;
  usp: string;
  best_before_value: number | null;
  best_before_unit: string;
  batch_no: string;
  /** Made on top of a shortage when there is no Max Stock or Min Order Qty (Sidharth, 2026-12-08). */
  retention_sample_qty?: string | null;
  lead_time_days: number | null;
  tds_section?: string;
  reverse_charge?: string;
  rcm_input_credit?: boolean;
  min_order_qty: string | null;
  preferred_supplier: number | null;
  preferred_supplier_name: string | null;
  customer: number | null;
  customer_name: string | null;
  /** Bill and Hold: the customer's own item this purchased item becomes once billed and kept. */
  customer_item: number | null;
  customer_item_name: string | null;
  customer_item_number: string | null;
  customer_item_customer: string | null;
  /** Customer Stock Report: the one customer a white-label pack we own is packed for. */
  stock_report_customer: number | null;
  stock_report_customer_name: string | null;
  batch_tracked: boolean;
  qc_required: boolean;
  qc_check_list: number | null;
  qc_check_list_name: string | null;
  default_request_type: string;
  maintain_stock: boolean;
  allow_purchase: boolean;
  purchase_charge: boolean;
  sales_charge: boolean;
  add_to_stock: string;
  allow_sales: boolean;
  offer_to_all: boolean;
  no_salesman_commission: boolean;
  no_purchaser_commission: boolean;
  /** Left out of a customer's Invoice Discount on a mixed bill. */
  no_invoice_discount: boolean;
  notes: string;
  is_active: boolean;
  units: ItemUnit[];
  gst_rates: GstRate[];
  party_names: PartyName[];
  plans: Plan[];
  warnings: string[];
  lock?: LockInfo;
};
export type GstRate = { valid_from: string; rate: string };
/** Stock Planning at one branch: how it fills a shortage, its safety stock and refill level (stock unit). */
export type Plan = {
  branch: number;
  branch_name?: string;
  company_name?: string;
  fulfilment: string;
  transfer_from: number | null;
  transfer_from_name?: string | null;
  transfer_days: number | null;
  safety_qty: string;
  order_up_to: string | null;
};
/** A Stock Planning line while it is edited: every box is text. */
type PlanRow = { branch: string; fulfilment: string; transfer_from: string; transfer_days: string; safety_qty: string; order_up_to: string };
const planRowOf = (p: Plan): PlanRow => ({
  branch: String(p.branch),
  fulfilment: p.fulfilment,
  transfer_from: p.transfer_from == null ? "" : String(p.transfer_from),
  transfer_days: p.transfer_days == null ? "" : String(p.transfer_days),
  safety_qty: plain(p.safety_qty),
  order_up_to: plain(p.order_up_to),
});
/** A branch that keeps stock, of any company of the group. */
type PlanBranch = { id: number; name: string; company: number; company_name: string; is_active: boolean };
/** What one customer or supplier calls the item: their own name and/or code. */
export type PartyName = { party: number; party_name?: string; party_kind?: string; name: string; code: string };
type PartyRow = { id: number; name: string; customer_number: string; vendor_number: string; is_active?: boolean };

const TYPES: [string, string][] = [
  ["goods", "Goods"],
  ["service", "Service"],
];
/** GST reverse charge on buying a service (Sidharth, 2026-12-01; core Item.REVERSE_CHARGES). */
export const REVERSE_CHARGES: [string, string][] = [
  ["", "No"],
  ["always", "Yes, always"],
  ["unless_forward", "Yes, unless the supplier charges GST on his bill"],
  ["non_company", "Yes, when the supplier is not a company"],
];

const REQUEST_TYPES: [string, string][] = [
  ["manufacture", "Manufacture"],
  ["purchase", "Purchase"],
  ["purchase_customer", "Purchase for Customer (Bill and Hold)"],
  ["customer_provided", "Customer Provided"],
];
const requestLabel = (code: string) => REQUEST_TYPES.find(([c]) => c === code)?.[1] ?? "";
/** How one branch fills a shortage: as the item's Main Fulfilment, or from another branch. */
const FULFILMENTS: [string, string][] = [
  ["purchase", "Purchase"],
  ["manufacture", "Manufacture"],
  ["transfer", "Transfer"],
  ["customer_provided", "Customer Provided"],
];
const fulfilmentLabel = (code: string) => FULFILMENTS.find(([c]) => c === code)?.[1] ?? code;
/** One Stock Planning line as the item shows it: "Sankrail-2: Transfer from Sankrail-1". */
const planHow = (p: Plan) =>
  p.fulfilment === "transfer" && p.transfer_from_name
    ? `Transfer from ${p.transfer_from_name}${p.transfer_days != null ? ` (${p.transfer_days} ${p.transfer_days === 1 ? "day" : "days"})` : ""}`
    : fulfilmentLabel(p.fulfilment);
const USED_FOR: [string, string][] = [
  ["purchase", "Purchase"],
  ["sales", "Sales"],
  ["stock", "Stock"],
  ["production", "Production"],
];
const stockCostLabel = (code: string) => STOCK_COST.find(([c]) => c === code)?.[1] ?? code;
const typeLabel = (code: string) => TYPES.find(([c]) => c === code)?.[1] ?? code;
const usedLabel = (code: string) => USED_FOR.find(([c]) => c === code)?.[1] ?? code;
const plain = (v: string | null) => (v === null || v === "" ? "" : String(Number(v)));
/** Lines from more than one company show the company before the branch. */
const multiCompany = (plans: { company_name?: string }[]) => new Set(plans.map((p) => p.company_name)).size > 1;
const showDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
/** The rate in force today: the latest row whose "from" date has come. */
// A GST row on the form: saved = it came with the item; open = an Owner clicked "Change" on it.
type RateRow = GstRate & { saved?: boolean; open?: boolean };

const rateToday = (rates: GstRate[]) => {
  const today = new Date().toISOString().slice(0, 10);
  return [...rates].filter((r) => r.valid_from <= today).pop();
};

/** `?form=new`, `?form=<id>` or `?form=copy-<id>` on #/items: this tab was opened to
 * add, change or duplicate one item (Sidharth, 2026-11-13), and shows only that form. */
function formParam(): string | null {
  const query = window.location.hash.split("?")[1] ?? "";
  return new URLSearchParams(query).get("form");
}

/** The name of the top-level group a group sits under. */
function groupTop(groups: { id: number; name: string; parent: number | null }[], id: number): string {
  let g = groups.find((x) => x.id === id);
  while (g && g.parent !== null) g = groups.find((x) => x.id === g!.parent);
  return g?.name ?? "";
}

/** `?view=<id>` on #/items: the item's own page (all its sections, read only). */
function viewParam(): number | null {
  const query = window.location.hash.split("?")[1] ?? "";
  const id = Number(new URLSearchParams(query).get("view"));
  return id > 0 ? id : null;
}

/** Open an item's own page (same tab; Close comes back to the list). */
/** "Customer", "Supplier" or both, from the numbers the party was given. */
const partyKind = (p?: { customer_number: string; vendor_number: string }) =>
  [p?.customer_number && "Customer", p?.vendor_number && "Supplier"].filter(Boolean).join(", ");

function openItemView(id: number) {
  openTab(`#/items?view=${id}`);
}

/** Open the add / change form of an item (same tab; Cancel comes back). */
function openItemForm(form: string) {
  openTab(`#/items?form=${form}`);
}

/** The form alone, in its own tab: Save and Cancel close the tab and the list refreshes. */
function ItemFormTab({ form, owner, companyId, partyCompanyId }: { form: string; owner: boolean; companyId?: number; partyCompanyId?: number }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (form === "new") {
      setItems([]);
      return;
    }
    // Only this item, not the whole list (12,000 items after the ERPNext import).
    api<Item>(`v1/items/${Number(form.replace("copy-", ""))}/`)
      .then((one) => setItems([one]))
      .catch((err: Error) => (err.message.includes("No such item") ? setItems([]) : setError(err.message)));
  }, [form]);
  const copy = form.startsWith("copy-");
  const target = form === "new" ? null : (items?.find((i) => i.id === Number(form.replace("copy-", ""))) ?? null);
  const toList = () => {
    window.location.hash = "#/items";
  };
  // `&new=<name>`: opened by "Create …" in an item picker; the picker takes the item once saved.
  const startName = useNewName();
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved("item_saved", saved);
    if (saved && form === "new" && startName) announceCreated("item", saved);
    closeOrStay(saved, toList);
  };
  const missing = form !== "new" && items !== null && target === null;
  const title = form === "new" ? "Add item" : copy ? "Duplicate item" : "Edit item";
  return (
    <section className="page item-edit">
      <ErrorNote error={error} />
      {missing && <p className="error">That item was not found.</p>}
      {items !== null && !missing && (
        <ItemForm
          title={title}
          item={copy ? null : target}
          copyOf={copy ? target : null}
          owner={owner}
          companyId={companyId}
          partyCompanyId={partyCompanyId}
          startName={form === "new" ? (startName ?? undefined) : undefined}
          onDone={(id, name) => finish(id ? { id, name: name ?? "" } : undefined)}
          onCancel={() => finish()}
        />
      )}
      {items === null && !error && <PageHeader title={title} />}
    </section>
  );
}

export function ItemsPage({ session, company }: { session: SignedIn; company?: Company }) {
  const form = formParam();
  const view = viewParam();
  if (form && session.permissions.includes("masters.edit")) return <ItemFormTab form={form} owner={session.user.is_owner} companyId={session.permissions.includes("stock.view") ? company?.id : undefined} partyCompanyId={company?.id} />;
  if (view) return <ItemViewPage id={view} session={session} company={company} />;
  return <ItemList session={session} company={session.permissions.includes("stock.view") ? company : undefined} partyCompanyId={company?.id} />;
}


function ItemList({ session, company, partyCompanyId }: { session: SignedIn; company?: Company; partyCompanyId?: number }) {
  const canEdit = session.permissions.includes("masters.edit");
  // Stock of the company picked at the top right, for those who may see stock.
  const stock = useItemStock(company?.id);
  const { units } = useUnits();
  // One page of 25 at a time, found on the server: the catalogue can hold thousands of items.
  const [data, setData] = useState<Paged<Item> | null>(null);
  const [page, setPage] = useKept("Items.page", 1);
  // What each column search box asks the server, by the column's search name.
  const [searches, setSearches] = useKept<Record<string, string>>("Items.searches", {});
  const [typed, setTyped] = useKept<Record<string, string>>("Items.typed", {});
  // `?group=<id>` (from the Items count on Item groups) shows that group and everything under it.
  const [groupFilter, setGroupFilter] = useState(hashParam("group") ?? "");
  const { groups: allGroups } = useItemGroups();
  const [selected, setSelected] = useState<Item | null>(null);
  // Ticked items, kept across pages, for "Set Stock Report Customer…" (Sidharth, 2026-12-05).
  const [ticked, setTicked] = useState<Record<number, boolean>>({});
  const [setting, setSetting] = useState(false);
  const tickedIds = Object.keys(ticked).filter((k) => ticked[Number(k)]).map(Number);
  const [inactive, setInactive] = useShowInactive();
  const [error, setError] = useState("");
  // Wait for a pause in typing before asking the server; a new search starts at page 1.
  useEffect(() => {
    if (JSON.stringify(typed) === JSON.stringify(searches)) return;
    const wait = setTimeout(() => {
      setSearches(typed);
      setPage(1);
      setSelected(null);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed, searches]);
  const turnPage = (p: number) => {
    setPage(p);
    setSelected(null);
  };
  const yes = (on: boolean) => (on ? "Yes" : "");
  // The TDS Section column shows the new number beside the old one kept on the item.
  const tdsSections = useTdsSections();
  const tdsShown = (code?: string) => {
    if (!code) return "";
    const sec = tdsSections.find((s) => s.code === code);
    return sec?.new_code ? `${code} · ${sec.new_code}` : code;
  };
  // Every column the list can show; each person picks theirs with "Choose Columns…" (Sidharth, 2026-11-24).
  const columns = useColumns<Item>("items", [
    { key: "no", label: "Item No", fixed: true, search: "no", cell: (i) => i.item_number },
    {
      key: "name",
      label: "Item Name",
      fixed: true,
      search: "name",
      cell: (i) => (
        <>
          {i.name}
          {!i.is_active && <span className="small"> · inactive</span>}
        </>
      ),
    },
    { key: "group", label: "Item Group", standard: true, search: "group_name", cell: (i) => i.item_group_name ?? "" },
    { key: "hsn", label: "HSN", standard: true, search: "hsn", cell: (i) => i.hsn },
    { key: "unit", label: "Stock Unit", standard: true, search: "unit", cell: (i) => labelFor(units, i.stock_unit, i.stock_unit_name) },
    {
      key: "gst",
      label: "GST Rate",
      standard: true,
      num: true,
      search: "gst",
      cell: (i) => {
        const rate = rateToday(i.gst_rates);
        return rate ? `${plain(rate.rate)}%` : "";
      },
    },
    ...(company
      ? [
          {
            key: "stock",
            label: "In Stock",
            standard: true,
            num: true,
            sort: false as const,
            cell: (i: Item) =>
              i.maintain_stock && (
                <a
                  href={`#/companies/${company.id}/stock-summary?item=${i.id}`}
                  title="See this item's stock by batch and bin"
                  onClick={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    openItemStock(company.id, i.id);
                  }}
                >
                  {qty(stock[String(i.id)] ?? "0")}
                </a>
              ),
          },
        ]
      : []),
    { key: "brand", label: "Brand", search: "brand", cell: (i) => i.brand_name ?? "" },
    { key: "origin", label: "Origin", search: "origin", cell: (i) => i.origin_name ?? "" },
    { key: "certifications", label: "Certifications", search: "certifications", sort: false as const, cell: (i) => (i.certification_names ?? []).join(", ") },
    { key: "type", label: "Goods or Service", cell: (i) => typeLabel(i.item_type) },
    { key: "delivery_hsn", label: "Delivery HSN", search: "delivery_hsn", cell: (i) => i.delivery_hsn ?? "" },
    { key: "mrp", label: "MRP (₹)", num: true, cell: (i) => (i.mrp ? Number(i.mrp).toFixed(2) : "") },
    { key: "supplier", label: "Preferred Supplier", search: "supplier", cell: (i) => i.preferred_supplier_name ?? "" },
    { key: "customer", label: "Customer (Customer Provided)", search: "customer", cell: (i) => i.customer_name ?? "" },
    { key: "report_customer", label: "Stock Report Customer", search: "report_customer", cell: (i) => i.stock_report_customer_name ?? "" },
    { key: "sales_unit", label: "Sales Unit", search: "sales_unit", cell: (i) => (i.sales_unit ? labelFor(units, i.sales_unit, i.sales_unit_name) : "") },
    { key: "purchase_unit", label: "Purchase Unit", search: "purchase_unit", cell: (i) => (i.purchase_unit ? labelFor(units, i.purchase_unit, i.purchase_unit_name) : "") },
    { key: "maintain_stock", label: "Maintain Stock", cell: (i) => yes(i.maintain_stock) },
    { key: "batches", label: "Track Batches", cell: (i) => yes(i.batch_tracked) },
    { key: "qc", label: "QC Required", cell: (i) => yes(i.qc_required) },
    { key: "allow_purchase", label: "Allow Purchase", cell: (i) => yes(i.allow_purchase) },
    { key: "allow_sales", label: "Allow Sales", cell: (i) => yes(i.allow_sales) },
    { key: "no_salesman_commission", label: "No Salesman Commission", cell: (i) => yes(i.no_salesman_commission) },
    { key: "no_invoice_discount", label: "No Invoice Discount", cell: (i) => yes(i.no_invoice_discount) },
    { key: "no_purchaser_commission", label: "No Purchaser Commission", cell: (i) => yes(i.no_purchaser_commission) },
    { key: "lead", label: "Lead Time (days)", num: true, cell: (i) => (i.lead_time_days == null ? "" : String(i.lead_time_days)) },
    { key: "moq", label: "Min Order Qty", num: true, cell: (i) => plain(i.min_order_qty) },
    // Sidharth 2026-11-26: see and fill in each item's TDS Section ("none" finds the empty ones).
    { key: "tds", label: "TDS Section", search: "tds", cell: (i) => tdsShown(i.tds_section) },
  ]);
  const sortKey = columns.sort;
  const reload = useCallback(() => {
    const q = new URLSearchParams({ page: String(page) });
    Object.entries(searches).forEach(([k, v]) => {
      if (v.trim()) q.set(k, v.trim());
    });
    if (groupFilter) q.set("group", groupFilter);
    if (inactive) q.set("inactive", "1");
    if (sortKey) q.set("sort", sortKey);
    return api<Paged<Item>>(`v1/items/?${q}`)
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((err: Error) => setError(err.message));
  }, [page, searches, groupFilter, inactive, sortKey]);
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  const shown = columns.shown;
  const onSearch = useCallback(
    (values: string[]) => {
      const next: Record<string, string> = {};
      shown.forEach((c, i) => {
        if (c.search && values[i]?.trim()) next[c.search] = values[i];
      });
      setTyped((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    },
    [shown],
  );
  // With tick boxes the first column has no search box.
  const onSearchRow = useCallback((values: string[]) => onSearch(canEdit ? values.slice(1) : values), [onSearch, canEdit]);
  const items = useMemo(() => data?.results ?? [], [data]);
  // Show one item at the right, even when it is not on this page (just saved, or opened by link).
  const show = useCallback((id: number) => {
    api<Item>(`v1/items/${id}/`).then(setSelected, () => undefined);
  }, []);
  // The add / change form is its own tab: when it saves, refresh and select the item.
  useCreated("item_saved", (c) => {
    reload();
    show(c.id);
  });
  const io = useExchange({
    master: "items",
    noun: "items",
    session,
    onImported: () => void reload(),
    // Print and PDF show the page as it is on screen, in the person's own columns.
    printScreen: { title: "Items" },
    extra: [columns.item, ...(canEdit ? [{ label: "Set Stock Report Customer…", onClick: () => setSetting(true) }] : [])],
    filter: {
      search: exportSearch(searches, { group: groupFilter, inactive }),
      count: data?.count ?? 0,
      active: !!(Object.values(searches).some((v) => v.trim()) || groupFilter),
    },
  });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId) {
      show(openId);
      opened();
    }
  }, [openId, show, opened]);

  const current = selected ?? items[0] ?? null;
  const pick = (i: Item) => setSelected(i);
  const onListKey = (e: KeyboardEvent<HTMLTableSectionElement>) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const at = current ? items.findIndex((i) => i.id === current.id) : -1;
    const next = items[Math.min(items.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))];
    if (next) {
      pick(next);
      document.getElementById(`item-${next.id}`)?.focus();
    }
  };
  const filtered = Object.values(searches).some((v) => v.trim()) || groupFilter;
  const groupName = allGroups.find((g) => String(g.id) === groupFilter)?.name;
  const count = data?.count ?? 0;

  return (
    <section className="page">
      <PageHeader
        title="Items"
        sub={
          <>
            {data === null ? "Loading…" : `${count.toLocaleString("en-IN")}${inactive ? "" : " active"} ${count === 1 ? "item" : "items"}${filtered ? " match" : ""}`}
            {groupFilter && (
              <>
                {` in ${groupName ?? "the group"} and the groups under it · `}
                <a
                  href="#/items"
                  onClick={(e) => {
                    e.preventDefault();
                    setGroupFilter("");
                    setPage(1);
                    window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}#/items`);
                  }}
                >
                  Show all items
                </a>
              </>
            )}
            {" · one catalogue for every company in the group"}
          </>
        }
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => openItemForm("new")}>Add item</button>}
          </>
        }
      />
      <ErrorNote error={error} />
      {io.panel}
      {columns.panel}
      {setting && (
        <SetReportCustomer
          ids={tickedIds}
          companyId={session.permissions.includes("masters.edit") ? partyCompanyId : undefined}
          onClose={() => setSetting(false)}
          onDone={() => {
            setSetting(false);
            setTicked({});
            reload();
          }}
        />
      )}
      <div className="side-layout">
        <div className="side-main">
          <table className="pick">
            <thead>
              <ColumnSearch key={(canEdit ? "tick," : "") + shown.map((c) => c.key).join(",")} onSearch={onSearchRow} />
              <tr>
                {canEdit && (
                  <th className="no-print tick-col" data-no-search="">
                    <input
                      type="checkbox"
                      aria-label="Tick every item on this page"
                      checked={items.length > 0 && items.every((i) => ticked[i.id])}
                      onChange={(e) => setTicked((was) => ({ ...was, ...Object.fromEntries(items.map((i) => [i.id, e.target.checked])) }))}
                    />
                  </th>
                )}
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody onKeyDown={onListKey}>
              {data !== null && items.length === 0 && (
                <tr>
                  <td colSpan={shown.length + (canEdit ? 1 : 0)} className="small">
                    {filtered ? "No items match." : "No items yet."}
                  </td>
                </tr>
              )}
              {items.map((i) => (
                <tr
                  key={i.id}
                  id={`item-${i.id}`}
                  tabIndex={0}
                  aria-selected={current?.id === i.id}
                  className={["ledger-row", i.is_active ? "" : "inactive", current?.id === i.id ? "selected" : ""].join(" ")}
                  onClick={() => pick(i)}
                  onDoubleClick={() => openItemView(i.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openItemView(i.id);
                  }}
                >
                  {canEdit && (
                    <td className="no-print tick-col" onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        aria-label={`Tick ${i.name}`}
                        checked={!!ticked[i.id]}
                        onChange={(e) => setTicked((was) => ({ ...was, [i.id]: e.target.checked }))}
                      />
                    </td>
                  )}
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {c.cell(i)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={data} noun="items" onPage={turnPage}>
            <ShowInactive
              noun="Items"
              on={inactive}
              onChange={(v) => {
                setInactive(v);
                turnPage(1);
              }}
            />
          </Pager>
          {items.length > 0 && (
            <p className="small no-print">
              Click an item to see its details at the right; double-click or press Enter to open it.
              {tickedIds.length > 0 && (
                <>
                  {` ${tickedIds.length.toLocaleString("en-IN")} ${tickedIds.length === 1 ? "item" : "items"} ticked · `}
                  <a href="#" onClick={(e) => { e.preventDefault(); setTicked({}); }}>Clear ticks</a>
                </>
              )}
            </p>
          )}
        </div>
        <div className="side-col" aria-label="Item details">
          {current ? (
            <>
              <SidePanel title="Item Details" tag={current.item_number}>
                <SideRows
                  rows={[
                    ["Goods or service", typeLabel(current.item_type)],
                    ["Item group", current.item_group_name ?? ""],
                    ["Brand", current.brand_name ?? ""],
                    ...(current.origin_name ? ([["Origin", current.origin_name]] as [string, string][]) : []),
                    ...(current.certification_names?.length ? ([["Certifications", current.certification_names.join(", ")]] as [string, string][]) : []),
                    ["HSN code", current.hsn],
                    ...(current.delivery_hsn ? ([["Delivery HSN", current.delivery_hsn]] as [string, string][]) : []),
                    ["Default unit", labelFor(units, current.stock_unit, current.stock_unit_name)],
                    ["GST rate today", rateToday(current.gst_rates) ? `${plain(rateToday(current.gst_rates)!.rate)}%` : ""],
                  ]}
                />
                <div className="side-buttons">
                  <button type="button" className="link" onClick={() => openItemView(current.id)}>
                    View
                  </button>
                  {canEdit && (
                    <button type="button" className="link" onClick={() => openItemForm(String(current.id))}>
                      Edit
                    </button>
                  )}
                  {canEdit && (
                    <button type="button" className="link" onClick={() => openItemForm(`copy-${current.id}`)}>
                      Duplicate
                    </button>
                  )}
                </div>
              </SidePanel>
              {company && current.maintain_stock && <ItemStockBox companyId={company.id} itemId={current.id} />}
              <ItemActivity item={current} />
            </>
          ) : (
            <SidePanel title="Item Details">
              <p className="small">Pick an item to see its details here.</p>
            </SidePanel>
          )}
        </div>
      </div>
    </section>
  );
}

/** Items list > Actions > "Set Stock Report Customer…": one customer for every ticked item. */
function SetReportCustomer({ ids, onClose, onDone, companyId }: { ids: number[]; onClose: () => void; onDone: () => void; companyId?: number }) {
  const [customer, setCustomer] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const { items: customers, onType } = useItemSearch<PartyRow>("v1/parties/?side=customer", [customer]);
  const save = (clear: boolean) => {
    setBusy(true);
    api<{ changed: number; skipped: number }>("v1/items/stock-report-customer/", { items: ids, customer: clear ? null : Number(customer) }, "POST")
      .then((r) => {
        setNote(`${r.changed} changed${r.skipped ? `; ${r.skipped} Customer Provided left as they are` : ""}.`);
        setTimeout(onDone, 1200);
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };
  const n = ids.length;
  return (
    <Section title="Set Stock Report Customer">
      {n === 0 ? (
        <p className="small">Tick the items first, in the box at the left of each row (ticks stay as you turn pages).</p>
      ) : (
        <div className="item-fields">
          <div className="item-cols wide">
            <label>
              Stock Report Customer
              <Combobox
                value={customer}
                onChange={setCustomer}
                placeholder="Type to search customers…"
                create={companyId ? partyCreatable("customer", companyId, () => undefined) : undefined}
                onType={onType}
                options={customers.map((x) => ({ value: String(x.id), label: x.customer_number ? `${x.name} (${x.customer_number})` : x.name }))}
              />
              <span className="small">
                Sets the {n.toLocaleString("en-IN")} ticked {n === 1 ? "item" : "items"}. "Customer Provided" items keep their own customer. Also a column
                "Stock Report Customer" in "Export to Excel" and "Import from Excel".
              </span>
            </label>
          </div>
        </div>
      )}
      <ErrorNote error={error} />
      {note && <p className="small">{note}</p>}
      <p>
        {n > 0 && (
          <button type="button" disabled={busy || !customer} onClick={() => save(false)}>
            Set for {n.toLocaleString("en-IN")} {n === 1 ? "Item" : "Items"}
          </button>
        )}{" "}
        {n > 0 && (
          <button type="button" className="link" disabled={busy} onClick={() => save(true)}>
            Clear for {n.toLocaleString("en-IN")} {n === 1 ? "Item" : "Items"}
          </button>
        )}{" "}
        <button type="button" className="secondary" onClick={onClose}>
          Cancel
        </button>
      </p>
    </Section>
  );
}

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="kv">
      {rows
        .filter(([, v]) => v)
        .map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
    </dl>
  );
}

function ItemActivity({ item }: { item: Item }) {
  return (
    <SidePanel title="Activity">
      <ChangeLog type="item" id={item.id} stamp={JSON.stringify(item)} />
    </SidePanel>
  );
}

/** The item's own page: every section, read only; Edit opens the form in a new tab. */
/** The view page's "Customer Prices": what each customer pays for the item (read only). */
function PricesView({ item, side }: { item: Item; side: "customer" | "supplier" }) {
  const [rows, setRows] = useState<(PriceRow & { id: number })[]>([]);
  useEffect(() => {
    api<(PriceRow & { id: number })[]>(`v1/items/${item.id}/${side}-prices/`).then(setRows);
  }, [item.id]);
  return (
    <Fold title={side === "supplier" ? "Supplier Prices" : "Customer Prices"} summary={`${rows.length} ${rows.length === 1 ? "price" : "prices"}`}>
      {rows.length === 0 ? (
        <p className="small">No {side} has its own price for this item.</p>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>{side === "supplier" ? "Supplier" : "Customer"}</th>
              <th>Unit</th>
              <th className="num">From Qty</th>
              <th className="num">Rate</th>
              <th>From Date</th>
              <th>Valid Upto</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.party_name}</td>
                <td>{r.unit_label}</td>
                <td className="num">{Number(r.min_qty)}</td>
                <td className="num">{Number(r.rate).toFixed(2)}</td>
                <td>{longDate(r.from_date)}</td>
                <td>{r.valid_upto ? longDate(r.valid_upto) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Fold>
  );
}

/** The item's Expense Account in each company, on the item's own page. */
function AccountsView({ itemId }: { itemId: number }) {
  const [rows] = useItemAccounts(itemId);
  return (
    <Fold title="Accounts" summary={accountsSummary(rows)}>
      <Facts
        rows={(rows ?? []).map((r) => [
          `Expense Account, ${r.company_name}`,
          r.expense_ledger_name || (r.group_ledger_name ? `From item group: ${r.group_ledger_name}` : "From item group (not set)"),
        ])}
      />
    </Fold>
  );
}

/** Why a section of a saved item is not used, as on the form (Sidharth, 2026-12-08). */
function sectionsOff(i: Item) {
  const cp = i.default_request_type === "customer_provided";
  const makes = i.default_request_type === "manufacture" || i.plans.some((p) => p.fulfilment === "manufacture");
  const buys = i.default_request_type === "purchase" || i.default_request_type === "purchase_customer" || i.allow_purchase || i.plans.some((p) => p.fulfilment === "purchase");
  return {
    purchase: cp ? "Not used: a Customer Provided item is not bought." : buys ? undefined : 'Not used: "Allow Purchase" is off and nothing is bought.',
    sales: cp ? "Not used: a Customer Provided item is not sold." : i.allow_sales ? undefined : 'Not used: "Allow Sales" is off.',
    manufacturing: makes ? undefined : "Not used: Main Fulfilment is not Manufacture and no branch makes it.",
    cp: cp ? undefined : "Not used: Main Fulfilment is not Customer Provided.",
    stock: i.maintain_stock ? undefined : 'Not used: "Maintain Stock" is off.',
    accounts: cp ? "Not used: a Customer Provided item is only counted, never valued." : undefined,
  };
}

/** The supplier or customer names of a saved item, under Purchase or Sales. */
function ViewNames({ rows, kind }: { rows: PartyName[]; kind: "Customer" | "Supplier" }) {
  const mine = rows.filter((r) => (r.party_kind ?? "").includes(kind));
  if (mine.length === 0) return null;
  return (
    <table className="grid">
      <thead>
        <tr>
          <th>{kind}</th>
          <th>Their Item Name</th>
          <th>Their Item Code</th>
        </tr>
      </thead>
      <tbody>
        {mine.map((r) => (
          <tr key={r.party}>
            <td>{r.party_name}</td>
            <td>{r.name}</td>
            <td>{r.code}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ItemViewPage({ id, session, company }: { id: number; session: SignedIn; company?: Company }) {
  const canEdit = session.permissions.includes("masters.edit");
  const { units } = useUnits();
  const unit = (id: number | null, name: string | null) => labelFor(units, id, name);
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    api<Item>(`v1/items/${id}/`)
      .then((one) => setItems([one]))
      .catch((err: Error) => (err.message.includes("No such item") ? setItems([]) : setError(err.message)));
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("item_saved", reload);
  // The page opens in its own tab: Close shuts it (or shows the list if it was opened by hand).
  const close = () =>
    closeThisTab(() => {
      window.location.hash = "#/items";
    });
  const i = items?.find((x) => x.id === id) ?? null;
  const rate = i ? rateToday(i.gst_rates) : undefined;
  const off = i ? sectionsOff(i) : { purchase: undefined, sales: undefined, manufacturing: undefined, cp: undefined, stock: undefined, accounts: undefined };
  return (
    <section className="page">
      <PageHeader
        title={i?.name ?? "Item"}
        sub={i ? `${i.item_number} · ${typeLabel(i.item_type)}${i.maintain_stock ? " · Stock kept" : ""}${i.is_active ? "" : " · inactive"}` : undefined}
        actions={
          <>
            {i && canEdit && (
              <button type="button" className="link" onClick={() => openItemForm(`copy-${i.id}`)}>
                Duplicate
              </button>
            )}
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {i && canEdit && <button onClick={() => openItemForm(String(i.id))}>Edit</button>}
          </>
        }
      />
      <ErrorNote error={error} />
      {items !== null && !i && <p className="error">That item was not found.</p>}
      {i && (
        <div className="side-layout">
          <div className="side-main">
            <FoldAllBoxes />
            <Fold
              open
              title="General"
              summary={[typeLabel(i.item_type), i.item_group_name, i.hsn && `HSN ${i.hsn}`, i.default_request_type && `Main Fulfilment ${requestLabel(i.default_request_type)}`]
                .filter(Boolean)
                .join(" · ")}
            >
              <Facts
                rows={[
                  ["Goods or service", typeLabel(i.item_type)],
                  ["Item group", i.item_group_name ?? ""],
                  ["HSN code", i.hsn],
                  ...(i.delivery_hsn ? ([["Delivery HSN code", i.delivery_hsn]] as [string, string][]) : []),
                  ...(i.delivery_hsn ? ([["Delivery Description", i.delivery_description || i.name]] as [string, string][]) : []),
                  ["Default unit of measure", unit(i.stock_unit, i.stock_unit_name)],
                  ["Brand", i.brand_name ?? ""],
                  ["Origin", i.origin_name ?? ""],
                  ["Main Fulfilment", requestLabel(i.default_request_type) || "Not set"],
                  ["Used For", [i.allow_sales && "Sales", i.allow_purchase && "Purchase", i.maintain_stock && "Stock kept"].filter(Boolean).join(", ") || "Nothing ticked"],
                  ["Notes", i.notes],
                ]}
              />
            </Fold>
            <Fold title="Certifications" summary={(i.certification_names ?? []).join(" · ") || "None ticked"}>
              <p>{(i.certification_names ?? []).join(", ") || <span className="small">No certification ticked.</span>}</p>
            </Fold>
            {session.permissions.includes("stock.view") &&
              (!i.maintain_stock ? (
                <Fold off title="Inventory" summary="Not used: stock is not kept for this item." />
              ) : company ? (
                <ItemInventory companyId={company.id} itemId={i.id} />
              ) : (
                <Fold title="Inventory" summary="Pick a company at the top right" />
              ))}
            {off.purchase ? (
              <Fold off title="Purchase" summary={off.purchase} />
            ) : (
              <>
                <Fold title="Purchase" summary={[i.preferred_supplier_name, i.lead_time_days !== null && `Lead time ${i.lead_time_days} days`].filter(Boolean).join(" · ")}>
                  <Facts
                    rows={[
                      ["Preferred supplier", i.preferred_supplier_name ?? ""],
                      ["Lead time", i.lead_time_days === null ? "" : `${i.lead_time_days} days`],
                      ["Default purchase unit", unit(i.purchase_unit, i.purchase_unit_name)],
                      ["TDS Section", i.tds_section || (i.item_type === "goods" ? "None (194Q when the company deducts it)" : "None")],
                      ["Purchaser commission", i.no_purchaser_commission ? "None" : "Given"],
                      ...(i.item_type === "service"
                        ? ([
                            ["Use as Purchase Charge", i.purchase_charge ? "Yes" : "No"],
                            ...(i.purchase_charge ? [["Add to Stock Cost", stockCostLabel(i.add_to_stock)]] : []),
                          ] as [string, string][])
                        : []),
                  ...(i.item_type === "service"
                        ? ([
                            [
                              "Reverse Charge",
                              i.reverse_charge
                                ? `${REVERSE_CHARGES.find(([v]) => v === i.reverse_charge)?.[1] ?? i.reverse_charge} · input credit ${i.rcm_input_credit === false ? "cannot" : "can"} be claimed`
                                : "No",
                            ],
                          ] as [string, string][])
                        : []),
                    ]}
                  />
                  {i.purchase_description && <div className="rich">{i.purchase_description}</div>}
                  <ViewNames rows={i.party_names} kind="Supplier" />
                </Fold>
                <PricesView item={i} side="supplier" />
              </>
            )}
            {off.sales ? (
              <Fold off title="Sales" summary={off.sales} />
            ) : (
              <>
                <Fold title="Sales" summary={[i.stock_report_customer_name && `Packed for ${i.stock_report_customer_name}`, i.customer_item_number && "Sale And CA Stock"].filter(Boolean).join(" · ")}>
                  <Facts
                    rows={[
                      ["Default sales unit", unit(i.sales_unit, i.sales_unit_name)],
                      ["Offer to all", i.offer_to_all ? "Yes" : "No"],
                      ["Salesman commission", i.no_salesman_commission ? "None" : "Given"],
                      ["Invoice Discount", i.no_invoice_discount ? "Not given" : "Given"],
                      ...(i.item_type === "service" ? ([["Use as Sales Charge", i.sales_charge ? "Yes" : "No"]] as [string, string][]) : []),
                      ["Stock Report Customer", i.stock_report_customer_name ?? ""],
                      ...(i.default_request_type === "purchase_customer"
                        ? ([
                            ["Customer's Own Item (CA Item)", i.customer_item_number ? `${i.customer_item_name} · ${i.customer_item_number}` : ""],
                            ["Customer", i.customer_item_customer ?? ""],
                          ] as [string, string][])
                        : []),
                    ]}
                  />
                  {i.sales_description && <div className="rich">{i.sales_description}</div>}
                  {i.export_description && (
                    <SideRows rows={[["Export Description", i.export_description]]} />
                  )}
                  <ViewNames rows={i.party_names} kind="Customer" />
                </Fold>
                <PricesView item={i} side="customer" />
              </>
            )}
            {off.manufacturing ? (
              <Fold off title="Manufacturing" summary={off.manufacturing} />
            ) : (
              <>
                <Fold
                  title="Manufacturing"
                  summary={[i.mrp ? `MRP ₹ ${plain(i.mrp)}` : "MRP not set", i.best_before_value !== null && `Best before ${i.best_before_value} ${i.best_before_unit}`].filter(Boolean).join(" · ")}
                >
                  <Facts
                    rows={[
                      ["Batch No", i.batch_no],
                      ["Best before", i.best_before_value === null ? "" : `${i.best_before_value} ${i.best_before_unit}`],
                      ["MRP", i.mrp === null ? "" : `₹ ${plain(i.mrp)}`],
                      ["USP", i.usp],
                      ["Retention Sample Qty", i.retention_sample_qty == null ? "" : plain(i.retention_sample_qty)],
                    ]}
                  />
                  <p className="small">Pack details, printed on the Work Order.</p>
                </Fold>
                <ItemBoms item={i.id} canEdit={canEdit} />
              </>
            )}
            {off.cp ? (
              <Fold off title="Customer Provided" summary={off.cp} />
            ) : (
              <Fold open title="Customer Provided" summary={i.customer_name ?? "Customer not set"}>
                <Facts rows={[["Customer", i.customer_name ?? "Customer not set"]]} />
              </Fold>
            )}
            <Fold title="GST Rates" summary={rate ? `${plain(rate.rate)}% from ${showDate(rate.valid_from)} (in force)` : "No rate set"}>
              {i.gst_rates.length > 0 && (
                <table className="grid">
                  <thead>
                    <tr>
                      <th>From</th>
                      <th className="num">GST rate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...i.gst_rates].reverse().map((r) => (
                      <tr key={r.valid_from}>
                        <td>
                          {showDate(r.valid_from)}
                          {r === rate && <span className="pill on">In force</span>}
                        </td>
                        <td className="num">{plain(r.rate)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Fold>
            {off.stock ? (
              <Fold off title="Stock And Planning" summary={off.stock} />
            ) : (
              <Fold
                title="Stock And Planning"
                summary={[i.batch_tracked ? "Batches tracked" : "Batches not tracked", i.qc_required ? "Quality check on receipt" : "", `${i.plans.length} ${i.plans.length === 1 ? "branch" : "branches"}`]
                  .filter(Boolean)
                  .join(" · ")}
              >
                <Facts
                  rows={[
                    ["Batches tracked", i.batch_tracked ? "Yes" : "No"],
                    ["Quality check on receipt", i.qc_required ? "Yes" : "No"],
                    ...(i.qc_required ? [["Quality check list", i.qc_check_list_name || "From its item group"] as [string, string]] : []),
                    ["Minimum order qty", i.min_order_qty === null ? "" : plain(i.min_order_qty)],
                  ]}
                />
              {i.plans.length > 0 ? (
                  <table className="grid">
                    <thead>
                      <tr>
                        <th>Branch</th>
                        <th>Fulfilment</th>
                        <th className="num">Safety Stock</th>
                        <th className="num">Max Stock</th>
                      </tr>
                    </thead>
                    <tbody>
                      {i.plans.map((p) => (
                        <tr key={p.branch}>
                          <td>{multiCompany(i.plans) ? `${p.company_name} › ${p.branch_name}` : p.branch_name}</td>
                          <td>{planHow(p)}</td>
                          <td className="num">{plain(p.safety_qty)}</td>
                          <td className="num">{p.order_up_to === null ? "—" : plain(p.order_up_to)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p className="small">No branch lines: the stock check does not look at this item.</p>
                )}
                {i.plans.length > 0 && <p className="small">Quantities in {unit(i.stock_unit, i.stock_unit_name)}.</p>}
              </Fold>
            )}
            <Fold
              title="Units Of Measure"
              summary={`${i.units.length} ${i.units.length === 1 ? "unit" : "units"}${i.units.length ? `: ${i.units.map((u) => unit(u.unit, u.unit_name)).join(", ")}` : ""}`}
            >
              <div className="table-scroll">
                <table className="grid unit-lines">
                  <thead>
                    <tr>
                      <th>Unit</th>
                      <th>Contains</th>
                      <th className="num">= {i.stock_unit_name ? unit(i.stock_unit, i.stock_unit_name) : "Stock unit"}</th>
                      <th>Size (Cm)</th>
                      <th className="num">Net Kg</th>
                      <th className="num">Gross Kg</th>
                      <th>Barcode</th>
                      <th>Used For</th>
                    </tr>
                  </thead>
                  <tbody>
                    {i.units.map((u) => (
                      <tr key={u.unit}>
                        <td>
                          <b>{unit(u.unit, u.unit_name)}</b>
                          {!u.contains_unit_name && <span className="pill"> Stock unit</span>}
                        </td>
                        <td>{u.contains_unit_name ? `${plain(u.contains_qty)} ${unit(u.contains_unit, u.contains_unit_name)}` : "—"}</td>
                        <td className="num">{plain(u.factor)}</td>
                        <td>
                          {u.length_cm && u.breadth_cm && u.height_cm
                            ? `${plain(u.length_cm)}×${plain(u.breadth_cm)}×${plain(u.height_cm)}`
                            : "—"}
                        </td>
                        <td className="num">{u.net_kg ? plain(u.net_kg) : "—"}</td>
                        <td className="num">{u.gross_kg ? plain(u.gross_kg) : "—"}</td>
                        <td>{u.barcode || "—"}</td>
                        <td>
                          {u.used_for.map((c) => (
                            <span key={c} className="pill on">
                              {usedLabel(c)}
                            </span>
                          ))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {i.warnings.map((w) => (
                <p key={w} className="small">
                  {w}
                </p>
              ))}
            </Fold>
            {off.accounts ? <Fold off title="Accounts" summary={off.accounts} /> : <AccountsView itemId={i.id} />}
            {company ? (
              <Connections companyId={company.id} kind="item" id={i.id} />
            ) : (
              <Fold title="Connections" summary="Pick a company at the top right" />
            )}
          </div>
          <div className="side-col">
            {company && session.permissions.includes("stock.view") && (
              <SetupCheckPanel itemId={i.id} companyId={company.id} stamp={JSON.stringify(i)} canEdit={canEdit} onSection={(k) => canEdit && openItemForm(`${i.id}&section=${k}`)} />
            )}
            <SidePanel title="Switches">
              <SideRows rows={[["Disabled", i.is_active ? "No" : "Yes"]]} />
            </SidePanel>
            <ShareWith type="item" id={i.id} master />
            <ItemActivity item={i} />
          </div>
        </div>
      )}
    </section>
  );
}

type Row = {
  unit: string;
  contains_qty: string;
  contains_unit: string;
  length_cm: string;
  breadth_cm: string;
  height_cm: string;
  net_kg: string;
  gross_kg: string;
  barcode: string;
  whole_numbers: boolean;
  used_for: string[];
};
const blankRow = (unit = ""): Row => ({
  unit,
  contains_qty: "",
  contains_unit: "",
  length_cm: "",
  breadth_cm: "",
  height_cm: "",
  net_kg: "",
  gross_kg: "",
  barcode: "",
  whole_numbers: true,
  used_for: [],
});
const rowOf = (u: ItemUnit): Row => ({
  unit: String(u.unit),
  contains_qty: plain(u.contains_qty),
  contains_unit: u.contains_unit === null ? "" : String(u.contains_unit),
  length_cm: plain(u.length_cm),
  breadth_cm: plain(u.breadth_cm),
  height_cm: plain(u.height_cm),
  net_kg: plain(u.net_kg),
  gross_kg: plain(u.gross_kg),
  barcode: u.barcode,
  whole_numbers: u.whole_numbers,
  used_for: u.used_for,
});

/** How many stock units each row holds, worked out down the chain (as the server does). */
function factors(stock: string, rows: Row[]): Map<string, number> {
  const f = new Map<string, number>([[stock, 1]]);
  for (let pass = 0; pass < rows.length; pass++)
    for (const r of rows) {
      if (f.has(r.unit) || !r.unit) continue;
      const below = f.get(r.contains_unit);
      const qty = Number(r.contains_qty);
      if (below !== undefined && qty > 0) f.set(r.unit, qty * below);
    }
  return f;
}

/** Where the item fields the server names on a refused Save live, for "Go to field" (SaveErrorPopup). */
const ITEM_FIELDS: Record<string, FieldPlace> = {
  name: { label: "Item Name" },
  item_group: { label: "Item group", section: "general" },
  brand: { label: "Brand", section: "general" },
  origin: { label: "Origin", section: "general" },
  certifications: { label: "Certifications", section: "certifications" },
  hsn: { label: "HSN code", section: "general" },
  delivery_hsn: { label: "Delivery HSN code", section: "general" },
  stock_unit: { label: "Default unit of measure", section: "general" },
  purchase_unit: { label: "Default Purchase Unit", section: "purchase" },
  purchase_charge: { label: "Use as Purchase Charge", section: "purchase" },
  reverse_charge: { label: "Reverse Charge", section: "purchase" },
  sales_unit: { label: "Default Sales Unit", section: "sales" },
  sales_charge: { label: "Use as Sales Charge", section: "sales" },
  party_names: { label: "Supplier Names", section: "purchase" },
  customer: { label: "Customer", section: "customer-provided" },
  gst_rates: { label: "GST Rates", section: "gst" },
  plans: { label: "By Branch", section: "stock" },
  units: { label: "Units Of Measure", section: "units" },
};

const ITEM_SECTIONS = ["general", "certifications", "purchase", "sales", "manufacturing", "customer-provided", "gst", "stock", "units", "accounts", "connections"] as const;
type ItemSection = "none" | (typeof ITEM_SECTIONS)[number];

/** One folding section of the item form. A section the item does not need (`off`) is a grey bar
 * saying why; it keeps whatever it holds and opens again once its tick or Main Fulfilment is set. */
function ItemFold(props: {
  k: ItemSection;
  tab: { isOpen: (k: ItemSection) => boolean; toggle: (k: ItemSection) => void };
  folds: Record<string, [string, string]>;
  off?: string;
  /** Shown at the right of an open section's heading ("* Required" on General). */
  note?: React.ReactNode;
  children: React.ReactNode;
}) {
  const [title, summary] = props.folds[props.k];
  const open = props.tab.isOpen(props.k) && !props.off;
  const top = useFoldTop<HTMLDivElement>(open);
  if (props.off)
    return (
      <div className="fold off">
        <div className="fold-head" aria-disabled="true">
          <span className="fold-title">{title}</span>
          <span className="fold-summary">{props.off}</span>
        </div>
      </div>
    );
  return (
    <div ref={top} className={"fold" + (open ? " open" : "")}>
      <button type="button" className="fold-head" aria-expanded={open} onClick={() => props.tab.toggle(props.k)}>
        <span className="fold-title">{title}</span>
        {!open && <span className="fold-summary">{summary}</span>}
        {open && props.note}
      </button>
      {open && <div className="fold-body">{props.children}</div>}
    </div>
  );
}

type SetupMark = { code: string; label: string; amber: boolean; skipped: boolean; fix: SetupFix };

/** "Setup Check" on the item form (Sidharth, 2026-12-08): what the automation still needs for this
 * item in the company picked at the top right, from Reports › Stock › Item Setup Check. "Fix ›" opens
 * the section here, or the item's main group at its Accounts, the supplier's ledger or a new BOM
 * (SetupFix.ts): in this tab from the item's view ("Close" comes back), in a new tab from the form
 * (it may not be saved yet). */
function SetupCheckPanel(props: { itemId: number; companyId: number; stamp: string; canEdit: boolean; inForm?: boolean; onSection: (s: string) => void }) {
  const { itemId, companyId, stamp, onSection } = props;
  const [marks, setMarks] = useState<SetupMark[] | null>(null);
  useEffect(() => {
    api<{ results: { marks: SetupMark[] }[] }>(`v1/companies/${companyId}/item-setup-check/?items=all&item=${itemId}`)
      .then((d) => setMarks((d.results[0]?.marks ?? []).filter((m) => !m.skipped)))
      .catch(() => setMarks(null));
  }, [itemId, companyId, stamp]);
  if (marks === null) return null;
  const fix = (m: SetupMark) => {
    const f = m.fix;
    if (f.kind === "item") return onSection(f.section);
    const href = setupFixHref(itemId, f, companyId, props.canEdit);
    return props.inForm ? openNewTab(href) : openTab(href);
  };
  return (
    <SidePanel title="Setup Check">
      <p className="small">What the automation still needs for this item (Reports › Stock › Item Setup Check).</p>
      {marks.length === 0 ? (
        <p className="small">✓ All set</p>
      ) : (
        <table className="grid">
          <tbody>
            {marks.map((m) => (
              <tr key={m.code}>
                <td>
                  <span className={`pill ${m.amber ? "warn" : "bad"}`}>{m.label}</span>
                </td>
                <td className="num">
                  <button type="button" className="link" onClick={() => fix(m)}>
                    Fix ›
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </SidePanel>
  );
}

function ItemForm(props: {
  title: string;
  item: Item | null;
  copyOf: Item | null;
  owner: boolean;
  companyId?: number;
  /** The company a customer or supplier made with "Create …" is added to (as its ledger). */
  partyCompanyId?: number;
  startName?: string;
  onDone: (savedId?: number, savedName?: string) => void;
  onCancel: () => void;
}) {
  const it = props.item;
  const locked = (field: string) => isLocked(it?.lock, field);
  const from = it ?? props.copyOf; // a duplicate starts as a copy but is saved as a new record
  // GST rates of an item in use (Sidharth, 2026-12-08): only an Owner changes them, and only from a day
  // after the item's last entry; a saved row that entries have taken is locked (the server refuses it too).
  const rateInUse = !!it?.lock?.in_use.length;
  const entriesUntil = (it?.lock as { entries_until?: string | null } | undefined)?.entries_until ?? "";
  const todayIso = new Date().toLocaleDateString("en-CA");
  const nextFree = entriesUntil
    ? new Date(new Date(`${entriesUntil}T00:00:00`).getTime() + 86400000).toLocaleDateString("en-CA")
    : undefined;
  // Saved rows read as plain lines with "Edit", like Units Of Measure (Sidharth, 2026-12-10); rows that
  // entries have taken stay locked with a padlock.
  const rateFixed = (r: RateRow) =>
    rateInUse &&
    (!props.owner ||
      (!!entriesUntil && r.valid_from !== "" && r.valid_from <= entriesUntil && (it?.gst_rates ?? []).some((o) => o.valid_from === r.valid_from && Number(o.rate) === Number(r.rate))));
  const { units, refresh: refreshUnits } = useUnits();
  const newUnit = creatable("unit", "units", refreshUnits);
  const [name, setName] = useState(props.copyOf ? `${props.copyOf.name} (copy)` : (it?.name ?? props.startName ?? ""));
  const [type, setType] = useState(from?.item_type ?? "goods");
  const [stocked, setStocked] = useState(from?.maintain_stock ?? true); // "Maintain stock", whatever the type
  const [disabled, setDisabled] = useState(it ? !it.is_active : false);
  const [allowPurchase, setAllowPurchase] = useState(from?.allow_purchase ?? true);
  const [purchaseCharge, setPurchaseCharge] = useState(from?.purchase_charge ?? false);
  const [salesCharge, setSalesCharge] = useState(from?.sales_charge ?? false);
  const [addToStock, setAddToStock] = useState(from?.add_to_stock ?? "value");
  const [allowSales, setAllowSales] = useState(from?.allow_sales ?? true);
  const [offerAll, setOfferAll] = useState(from?.offer_to_all ?? false);
  const [noSalesmanCommission, setNoSalesmanCommission] = useState(from?.no_salesman_commission ?? false);
  const [noInvoiceDiscount, setNoInvoiceDiscount] = useState(from?.no_invoice_discount ?? false);
  const [noPurchaserCommission, setNoPurchaserCommission] = useState(from?.no_purchaser_commission ?? false);
  const [stock, setStock] = useState(from ? String(from.stock_unit) : "");
  const { groups: itemGroups, refresh: refreshGroups } = useItemGroups();
  const newGroup = creatable("item_group", "item-groups", refreshGroups);
  const groupNames = groupPaths(itemGroups);
  const parents = new Set(itemGroups.map((g) => g.parent)); // groups with sub-groups are not offered
  const topGroup = (() => {
    let g = itemGroups.find((x) => String(x.id) === (it?.item_group ? String(it.item_group) : ""));
    while (g && g.parent !== null) g = itemGroups.find((x) => x.id === g!.parent);
    return g?.name ?? "";
  })();
  const [group, setGroup] = useState(from?.item_group == null ? "" : String(from.item_group));
  const { brands, refresh: refreshBrands } = useBrands();
  const newBrand = creatable("brand", "brands", refreshBrands);
  const [brand, setBrand] = useState(from?.brand == null ? "" : String(from.brand));
  const { rows: origins, refresh: refreshOrigins } = useNamedList("origins");
  const newOrigin = creatable("origin", "origins", refreshOrigins);
  const [origin, setOrigin] = useState(from?.origin == null ? "" : String(from.origin));
  const { rows: allCerts } = useNamedList("certifications");
  const [certs, setCerts] = useState<number[]>(from?.certifications ?? []);
  // A disabled certification still shows where it is ticked; it is not offered for new ticks.
  const certsShown = allCerts.filter((c) => c.is_active || certs.includes(c.id));
  const [hsn, setHsn] = useState(from?.hsn ?? "");
  const [deliveryHsn, setDeliveryHsn] = useState(from?.delivery_hsn ?? "");
  // "Delivery Description" follows the item name on a new item until the person edits it (Sidharth, 2026-12-19).
  const [deliveryText, setDeliveryText] = useState(from?.delivery_description ?? "");
  const [deliveryOwn, setDeliveryOwn] = useState(Boolean(from?.delivery_description) || Boolean(it));
  const deliveryShown = deliveryOwn ? deliveryText : name;
  const [mrp, setMrp] = useState(from?.mrp == null ? "" : plain(from.mrp));
  const [usp, setUsp] = useState(from?.usp ?? "");
  const [bestBefore, setBestBefore] = useState(from?.best_before_value == null ? "" : String(from.best_before_value));
  const [bestBeforeUnit, setBestBeforeUnit] = useState(from?.best_before_unit ?? "days");
  const [batchNo, setBatchNo] = useState(from?.batch_no ?? "");
  const [retention, setRetention] = useState(from?.retention_sample_qty == null ? "" : plain(from.retention_sample_qty));
  const [tdsSection, setTdsSection] = useState(from?.tds_section ?? "");
  const [reverseCharge, setReverseCharge] = useState(from?.reverse_charge ?? "");
  const [rcmCredit, setRcmCredit] = useState(from?.rcm_input_credit === false ? "no" : "yes");
  const [leadTime, setLeadTime] = useState(from?.lead_time_days == null ? "" : String(from.lead_time_days));
  const [minOrder, setMinOrder] = useState(from?.min_order_qty == null ? "" : plain(from.min_order_qty));
  const [supplier, setSupplier] = useState(from?.preferred_supplier == null ? "" : String(from.preferred_supplier));
  // Stock Planning: one line per branch, edited in place (a duplicate copies them).
  const [plans, setPlans] = useState<PlanRow[]>((from?.plans ?? []).map(planRowOf));
  const [planBranches, setPlanBranches] = useState<PlanBranch[]>([]);
  const [batches, setBatches] = useState(from?.batch_tracked ?? false);
  // Quality settings are the Owner's: a duplicate made by anyone else starts without them.
  const qcFrom = it || props.owner ? from : null;
  const [qc, setQc] = useState(qcFrom?.qc_required ?? false);
  const [qcList, setQcList] = useState(qcFrom?.qc_check_list == null ? "" : String(qcFrom.qc_check_list));
  const { lists: checkLists } = useCheckLists();
  // The list its item group gives (or the nearest group above with one), for "From Item Group: …".
  const groupCheckList = useMemo(() => {
    let g = itemGroups.find((x) => String(x.id) === group);
    const seen = new Set<number>();
    while (g && !seen.has(g.id)) {
      if (g.qc_check_list_name) return g.qc_check_list_name;
      seen.add(g.id);
      g = g.parent === null ? undefined : itemGroups.find((x) => x.id === g!.parent);
    }
    return "";
  }, [itemGroups, group]);
  const [requestType, setRequestType] = useState(from?.default_request_type ?? "");
  const [owner, setOwner] = useState(from?.customer == null ? "" : String(from.customer));
  const [heldAs, setHeldAs] = useState(from?.customer_item == null ? "" : String(from.customer_item));
  const [reportTo, setReportTo] = useState(from?.stock_report_customer == null ? "" : String(from.stock_report_customer));
  const [notes, setNotes] = useState(from?.notes ?? "");
  const changeName = (v: string) => setName(v);
  const [salesText, setSalesText] = useState(from?.sales_description ?? "");
  const [exportText, setExportText] = useState(from?.export_description ?? "");
  const [salesUnit, setSalesUnit] = useState(from?.sales_unit == null ? "" : String(from.sales_unit));
  const [buyText, setBuyText] = useState(from?.purchase_description ?? "");
  const [buyUnit, setBuyUnit] = useState(from?.purchase_unit == null ? "" : String(from.purchase_unit));
  const [rates, setRates] = useState<RateRow[]>((from?.gst_rates ?? []).map((r) => ({ ...r, rate: plain(r.rate), saved: !!it })));
  // A duplicate starts with no customer or supplier names: a party's code belongs to one item only.
  const [names, setNames] = useState<PartyName[]>(props.copyOf ? [] : (from?.party_names ?? []).map((r) => ({ ...r })));
  // Customer and supplier names, split into Sales and Purchase (Sidharth, 2026-12-08). A party
  // that is both shows in both tables, which edit the same line.
  const namesOf = (kind: "Customer" | "Supplier") =>
    names.filter((r) => (partyKind(parties.find((x) => x.id === r.party)) || r.party_kind || "").includes(kind));
  const setPartyName = (party: number, change: Partial<PartyName>) => setNames(names.map((x) => (x.party === party ? { ...x, ...change } : x)));
  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  // Customers and suppliers are asked from the server as the person types, not all
  // 10,000 when the form opens (8 s on staging, Sidharth 2026-11-26).
  const { items: suppliers, onType: typeSupplier } = useItemSearch<PartyRow>("v1/parties/?side=supplier", [supplier], visits);
  const { items: customers, onType: typeCustomer } = useItemSearch<PartyRow>("v1/parties/?side=customer", [owner], visits);
  const { items: reportCustomers, onType: typeReportCustomer } = useItemSearch<PartyRow>("v1/parties/?side=customer", [reportTo], visits);
  // Bill and Hold picks among the customers' own items ("Customer Provided").
  const { items: theirItems, onType: typeTheirItem } = useItemSearch<{ id: number; name: string; item_number: string; customer_name: string | null }>(
    "v1/items/?request_type=customer_provided",
    [heldAs],
    visits,
  );
  const { items: parties, onType: typeParty } = useItemSearch<PartyRow>("v1/parties/", names.map((n) => n.party), visits);
  // "Create …" in the customer and supplier pickers (Sidharth 2026-12-10): added as a ledger of the
  // company being worked in; the picker takes the new party (the lists fetch it by its id).
  const newCustomer = props.partyCompanyId ? partyCreatable("customer", props.partyCompanyId, () => undefined) : undefined;
  const newSupplier = props.partyCompanyId ? partyCreatable("supplier", props.partyCompanyId, () => undefined) : undefined;
  useEffect(() => {
    api<PlanBranch[]>("v1/items/plan-branches/").then(setPlanBranches);
  }, [visits]);
  // Its own Expense Account per company (bills without goods receipt).
  const [accounts, setAccounts] = useItemAccounts(it && !props.copyOf ? it.id : null);
  // What customers pay for this item: one set of data with each customer's Item Prices.
  const [custPrices, setCustPrices] = useState<PriceRow[] | null>(null);
  useEffect(() => {
    if (!it || props.copyOf) return;
    api<(PriceRow & { min_qty: string; rate: string })[]>(`v1/items/${it.id}/customer-prices/`).then((r) =>
      setCustPrices(r.map(rowFromServer)),
    );
  }, [it, props.copyOf]);
  // What suppliers charge for this item. A duplicate can start with the original's lines.
  const [suppPrices, setSuppPrices] = useState<PriceRow[] | null>(null);
  const [copyPrices, setCopyPrices] = useState(true);
  const [copySource, setCopySource] = useState<PriceRow[]>([]);
  useEffect(() => {
    const source = it ?? props.copyOf;
    if (!source) return;
    api<(PriceRow & { min_qty: string; rate: string })[]>(`v1/items/${source.id}/supplier-prices/`).then((r) => {
      const rows = r.map(rowFromServer);
      if (it) setSuppPrices(rows);
      else setCopySource(rows);
    });
  }, [it, props.copyOf]);
  const [rows, setRows] = useState<Row[]>(
    (from?.units ?? []).map((u) => {
      const r = rowOf(u);
      return props.copyOf ? { ...r, barcode: "" } : r; // barcodes belong to one item
    }),
  );
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  // `&section=planning` (from Reports › Stock › Item Setup Check's "Fix ›") opens that section.
  const [tab, setTab] = useState<ItemSection>(() => {
    const asked = hashParam("section") as ItemSection | null;
    return asked && (ITEM_SECTIONS as readonly string[]).includes(asked) ? asked : "general";
  });
  const sections = useSectionsOpen<ItemSection>(tab, setTab, "none");

  const used = new Set(rows.map((r) => r.unit));
  const offered = (current: string) =>
    units.filter((u) => (u.is_active || String(u.id) === current) && (!used.has(String(u.id)) || String(u.id) === current));
  const unitName = (id: string) => labelFor(units, id);
  const fac = factors(stock, rows);
  const stockName = unitName(stock);
  const listed = [stock, ...rows.map((r) => r.unit)].filter((id, k, all) => id && all.indexOf(id) === k);
  const unitChoices = listed.map((id) => ({ value: id, label: unitName(id) }));
  const [centralRates, setCentralRates] = useState<{ rate: string; label: string }[]>([]);
  useEffect(() => {
    api<{ rate: string; label: string }[]>("v1/gst-rates/").then(setCentralRates);
  }, []);
  // The active central rates, plus a rate this item already holds that has since been disabled.
  const rateOptions = (current: string) => {
    const list = centralRates.map((c) => ({ value: plain(c.rate), label: c.label }));
    if (current && !list.some((o) => o.value === current)) list.push({ value: current, label: `GST ${current}%` });
    return list;
  };
  const setRate = (i: number, change: Partial<RateRow>) => setRates(rates.map((r, j) => (j === i ? { ...r, ...change } : r)));
  // One unit at a time is edited in the box under the list; the others show as one line each.
  const [editing, setEditing] = useState<number | null>(null);
  const [editBackup, setEditBackup] = useState<Row | null>(null); // null while adding a new unit
  const [unitError, setUnitError] = useState("");
  const startEdit = (i: number) => {
    setUnitError("");
    setEditBackup({ ...rows[i], used_for: [...rows[i].used_for] });
    setEditing(i);
  };
  const addUnit = () => {
    setUnitError("");
    setEditBackup(null);
    setRows([...rows, blankRow()]);
    setEditing(rows.length);
  };
  const cancelEdit = () => {
    if (editing === null) return;
    setRows(editBackup ? rows.map((r, j) => (j === editing ? editBackup : r)) : rows.filter((_, j) => j !== editing));
    setEditing(null);
    setEditBackup(null);
  };
  const finishEdit = () => {
    const r = editing === null ? undefined : rows[editing];
    if (!r) return;
    const isStock = r.unit !== "" && r.unit === stock;
    if (!r.unit) return setUnitError("Pick the unit.");
    if (!isStock && (!r.contains_qty.trim() || !r.contains_unit)) return setUnitError("Fill in how many of which unit it contains.");
    setUnitError("");
    setEditing(null);
    setEditBackup(null);
  };
  // An item in use keeps the units it had (unit and contents), but may take more (Sidharth, 2026-12-18).
  const unitKept = (unit: string) => locked("units") && (it?.units ?? []).some((u) => String(u.unit) === unit);
  const removeUnit = (i: number) => {
    setRows(rows.filter((_, j) => j !== i));
    if (editing !== null) setEditing(editing === i ? null : editing > i ? editing - 1 : editing);
  };
  const setRow = (i: number, change: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const toggleUsed = (i: number, code: string, on: boolean) =>
    setRow(i, { used_for: on ? [...rows[i].used_for, code] : rows[i].used_for.filter((c) => c !== code) });

  // A service that keeps stock (job work): the invoice uses the service code (HSN code),
  // the delivery challan and e-way bill use the goods code (Delivery HSN code).
  const jobWork = type === "service" && stocked;
  const num = (v: string) => (v.trim() === "" ? null : v.trim());
  // MRP may be typed as "Rs. 200", "Rs 200/-" or "₹200": keep the number only.
  const rupees = (v: string) => num(v.replace(/^\s*(rs\.?|inr|₹)\s*/i, "").replace(/\s*\/-\s*$/, "").replace(/,/g, ""));
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    // The General tab's boxes are not on screen while another tab is open, so
    // the browser cannot check them: check here and take the person there.
    if (!name.trim() || !stock || !hsn || !group || (jobWork && !deliveryHsn)) {
      setTab("general");
      // Named by field, so the save error popup offers "Go to field".
      const [field, message] = !name.trim()
        ? ["name", "Give the item name at the top."]
        : !stock
          ? ["stock_unit", "Pick the default unit of measure on the General tab."]
          : !hsn
            ? ["hsn", "Pick the HSN code on the General tab."]
            : !group
              ? ["item_group", "Pick the item group on the General tab."]
              : ["delivery_hsn", "Pick the delivery HSN code on the General tab."];
      setError(new ApiError(message, 400, undefined, undefined, { [field]: [message] }));
      return;
    }
    setBusy(true);
    const body = {
      name,
      item_type: type,
      maintain_stock: stocked,
      allow_purchase: allowPurchase,
      purchase_charge: type === "service" && purchaseCharge,
      sales_charge: type === "service" && salesCharge,
      add_to_stock: addToStock,
      allow_sales: allowSales,
      offer_to_all: offerAll,
      no_salesman_commission: noSalesmanCommission,
      no_invoice_discount: noInvoiceDiscount,
      no_purchaser_commission: noPurchaserCommission,
      is_active: !disabled,
      stock_unit: Number(stock),
      hsn,
      delivery_hsn: jobWork ? deliveryHsn : "",
      delivery_description: jobWork ? deliveryShown.trim() : "",
      item_group: group === "" ? null : Number(group),
      brand: brand === "" ? null : Number(brand),
      origin: origin === "" ? null : Number(origin),
      certifications: certs,
      mrp: rupees(mrp),
      usp: usp.trim(),
      best_before_value: num(bestBefore),
      best_before_unit: bestBeforeUnit,
      batch_no: batchNo,
      retention_sample_qty: num(retention),
      lead_time_days: num(leadTime),
      tds_section: tdsSection,
      reverse_charge: type === "service" ? reverseCharge : "",
      rcm_input_credit: rcmCredit !== "no",
      min_order_qty: num(minOrder),
      preferred_supplier: supplier ? Number(supplier) : null,
      plans: plans
        .filter((p) => p.branch)
        .map((p) => ({
          branch: Number(p.branch),
          fulfilment: p.fulfilment,
          transfer_from: p.fulfilment === "transfer" && p.transfer_from ? Number(p.transfer_from) : null,
          transfer_days: p.fulfilment === "transfer" ? num(p.transfer_days) : null,
          safety_qty: p.safety_qty.trim() || "0",
          order_up_to: num(p.order_up_to),
        })),
      batch_tracked: batches,
      qc_required: qc,
      qc_check_list: qc && qcList ? Number(qcList) : null,
      default_request_type: requestType,
      customer: requestType === "customer_provided" && owner ? Number(owner) : null,
      customer_item: requestType === "purchase_customer" && heldAs ? Number(heldAs) : null,
      stock_report_customer: requestType !== "customer_provided" && reportTo ? Number(reportTo) : null,
      notes,
      sales_description: salesText,
      export_description: exportText,
      sales_unit: salesUnit ? Number(salesUnit) : null,
      purchase_description: buyText,
      purchase_unit: buyUnit ? Number(buyUnit) : null,
      gst_rates: rates.filter((r) => r.valid_from || r.rate).map((r) => ({ valid_from: r.valid_from, rate: r.rate.trim() })),
      party_names: names.filter((r) => r.party).map((r) => ({ party: r.party, name: r.name.trim(), code: r.code.trim() })),
      units: rows
        .filter((r) => r.unit)
        .map((r) => ({
          unit: Number(r.unit),
          contains_qty: r.unit === stock ? null : num(r.contains_qty),
          contains_unit: r.unit === stock || !r.contains_unit ? null : Number(r.contains_unit),
          length_cm: num(r.length_cm),
          breadth_cm: num(r.breadth_cm),
          height_cm: num(r.height_cm),
          net_kg: num(r.net_kg),
          gross_kg: num(r.gross_kg),
          barcode: r.barcode,
          whole_numbers: r.whole_numbers,
          used_for: r.used_for,
        })),
    };
    try {
      const saved = it ? await api<Item>(`v1/items/${it.id}/`, body, "PATCH") : await api<Item>("v1/items/", body);
      if (it && custPrices !== null) await api(`v1/items/${saved.id}/customer-prices/`, priceBody(custPrices), "PUT");
      if (it && suppPrices !== null) await api(`v1/items/${saved.id}/supplier-prices/`, priceBody(suppPrices), "PUT");
      if (it && accounts !== null) await saveItemAccounts(saved.id, accounts);
      if (!it && props.copyOf && copyPrices && copySource.length > 0) {
        // The copy keeps every supplier line whose unit the new item also has.
        const has = new Set(saved.units.map((u) => u.unit));
        await api(`v1/items/${saved.id}/supplier-prices/`, priceBody(copySource.filter((r) => r.unit && has.has(r.unit))), "PUT");
      }
      props.onDone(saved.id, saved.name);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  const supplierName = suppliers.find((x) => String(x.id) === supplier)?.name ?? from?.preferred_supplier_name ?? "";
  const many = new Set(planBranches.map((b) => b.company)).size > 1;
  const branchLabel = (b: PlanBranch) => (many ? `${b.company_name} › ${b.name}` : b.name);
  const setPlan = (k: number, change: Partial<PlanRow>) => setPlans(plans.map((p, j) => (j === k ? { ...p, ...change } : p)));
  // By Branch reads like Units Of Measure (Sidharth, 2026-12-18): saved lines as plain rows with
  // "Edit", one line at a time edited in the box under them and kept with "Done".
  const [planEditing, setPlanEditing] = useState<number | null>(null);
  const [planBackup, setPlanBackup] = useState<PlanRow | null>(null); // null while adding a new line
  const [planError, setPlanError] = useState("");
  const addPlan = () => {
    setPlanError("");
    setPlanBackup(null);
    setPlans([...plans, { branch: "", fulfilment: requestType === "purchase_customer" ? "purchase" : requestType || "purchase", transfer_from: "", transfer_days: "", safety_qty: "", order_up_to: "" }]);
    setPlanEditing(plans.length);
  };
  const startPlanEdit = (k: number) => {
    setPlanError("");
    setPlanBackup({ ...plans[k] });
    setPlanEditing(k);
  };
  const cancelPlanEdit = () => {
    if (planEditing === null) return;
    setPlans(planBackup ? plans.map((p, j) => (j === planEditing ? planBackup : p)) : plans.filter((_, j) => j !== planEditing));
    setPlanEditing(null);
    setPlanBackup(null);
  };
  const finishPlanEdit = () => {
    const p = planEditing === null ? undefined : plans[planEditing];
    if (!p) return;
    if (!p.branch) return setPlanError("Pick the branch.");
    if (!p.fulfilment) return setPlanError("Pick the fulfilment.");
    if (p.fulfilment === "transfer" && !p.transfer_from) return setPlanError("Pick the branch it is transferred from.");
    if (!p.safety_qty.trim()) return setPlanError("Fill in the safety stock (0 if none).");
    setPlanError("");
    setPlanEditing(null);
    setPlanBackup(null);
  };
  const removePlan = (k: number) => {
    setPlans(plans.filter((_, j) => j !== k));
    if (planEditing !== null) setPlanEditing(planEditing === k ? null : planEditing > k ? planEditing - 1 : planEditing);
  };
  const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const supplierNames = namesOf("Supplier").length;
  const customerNames = namesOf("Customer").length;
  const folds: Record<string, [string, string]> = {
    general: ["General", [typeLabel(type), hsn && `HSN ${hsn}`, requestType && `Main Fulfilment ${requestLabel(requestType)}`].filter(Boolean).join(" · ")],
    certifications: [
      "Certifications",
      allCerts
        .filter((c) => certs.includes(c.id))
        .map((c) => c.name)
        .join(" · ") || "None ticked",
    ],
    purchase: [
      "Purchase",
      [supplierName, leadTime ? `Lead time ${leadTime} days` : "", supplierNames ? count(supplierNames, "supplier name", "supplier names") : "", suppPrices?.length ? count(suppPrices.length, "price", "prices") : ""]
        .filter(Boolean)
        .join(" · "),
    ],
    sales: [
      "Sales",
      [customerNames ? count(customerNames, "customer name", "customer names") : "", custPrices?.length ? count(custPrices.length, "price", "prices") : ""].filter(Boolean).join(" · "),
    ],
    manufacturing: ["Manufacturing", [mrp ? `MRP ₹ ${mrp}` : "", bestBefore ? `Best before ${bestBefore} ${bestBeforeUnit}` : ""].filter(Boolean).join(" · ")],
    "customer-provided": ["Customer Provided", customers.find((x) => String(x.id) === owner)?.name ?? from?.customer_name ?? ""],
    gst: ["GST Rates", count(rates.length, "rate", "rates")],
    stock: [
      "Stock And Planning",
      [batches ? "Batches tracked" : "", qc ? "Quality check on receipt" : "", minOrder ? `Min order ${minOrder}` : "", count(plans.length, "branch", "branches")].filter(Boolean).join(" · "),
    ],
    units: ["Units Of Measure", count(rows.length, "unit", "units")],
    accounts: ["Accounts", accountsSummary(accounts)],
    connections: ["Connections", "Shown on the item's page"],
  };
  // Which sections the item needs (Sidharth, 2026-12-08): the others show as a grey bar saying why,
  // and keep whatever they already hold.
  const cpItem = requestType === "customer_provided";
  const offWhy = {
    purchase: cpItem
      ? "Not used: a Customer Provided item is not bought."
      : requestType === "purchase" || requestType === "purchase_customer" || allowPurchase || plans.some((p) => p.fulfilment === "purchase")
        ? undefined
        : 'Not used: "Allow Purchase" is off and nothing is bought. Tick "Allow Purchase" in General to open it.',
    sales: cpItem ? "Not used: a Customer Provided item is not sold." : allowSales ? undefined : 'Not used: "Allow Sales" is off. Tick it in General to open it.',
    manufacturing:
      requestType === "manufacture" || plans.some((p) => p.fulfilment === "manufacture") ? undefined : "Not used: Main Fulfilment is not Manufacture and no branch makes it.",
    cp: cpItem ? undefined : "Not used: Main Fulfilment is not Customer Provided.",
    stock: stocked ? undefined : 'Not used: "Maintain Stock" is off.',
    accounts: cpItem ? "Not used: a Customer Provided item is only counted, never valued." : undefined,
  };
  return (
    <>
      <PageHeader
        title={props.title}
        sub={withSavedNote(it ? `${it.item_number} · ${typeLabel(type)}${stocked ? " · Stock kept" : ""}${disabled ? " · Disabled" : ""}` : undefined)}
        actions={
          <>
            <button type="button" className="link" onClick={props.onCancel}>
              Close
            </button>
            <SaveButtons formId="item-form" busy={busy} />
          </>
        }
      />
      <form id="item-form" className="side-layout" onSubmit={save}>
        <div className="side-main">
      <div className="item-head">
        <label className="item-title">
          <span className="req small">Item name</span>
          <input
            required
            autoFocus
            maxLength={120}
            placeholder="Item name"
            aria-label="Item name"
            value={name}
            onChange={(e) => changeName(e.target.value)}
          />
        </label>
        <p className="item-sub">
          <b>{it?.item_number ?? "Number given when you save"}</b>
          <span className="tag">{typeLabel(type)}</span>
          <span className="tag">{stocked ? "Stock kept" : "No stock kept"}</span>
          {disabled && <span className="tag">Disabled</span>}
        </p>
      </div>

        <InUseNote lock={it?.lock} />
        <FoldAll onExpand={() => sections.expand([...ITEM_SECTIONS])} onCollapse={sections.collapse} />
        <ItemFold k="general" tab={sections} folds={folds} note={<RequiredNote />}>
        {true && (
        <Section>
          <div className="item-general single">
            <div>
              <label>
                <span className="req">Goods or service</span>
                <Locked on={locked("item_type")}>
                  <Combobox value={type} onChange={setType} options={TYPES.map(([value, label]) => ({ value, label }))} />
                </Locked>
              </label>
              <label>
                <span className="req">Item group</span>
                {it && it.lock && it.lock.in_use.length > 0 && topGroup && <Hint>In use: can move only to another group under {topGroup}.</Hint>}
                <Combobox
                  required
                  value={group}
                  placeholder="Type to search groups…"
                  options={itemGroups
                    .filter((g) => (g.is_active && !parents.has(g.id)) || String(g.id) === group)
                    .filter((g) => !(it?.lock?.in_use.length) || !topGroup || groupTop(itemGroups, g.id) === topGroup)
                    .map((g) => ({ value: String(g.id), label: groupNames.get(g.id) ?? g.name }))}
                  onChange={setGroup}
                  create={newGroup}
                />
              </label>
              <label>
                <span className="req">HSN code</span>
                {jobWork && <span className="small"> (the service code, used on the invoice)</span>}
                <Locked on={locked("hsn")}>
                  <HsnPicker value={hsn} onChange={setHsn} />
                </Locked>
                <RequestAdditionLink kind="hsn" />
              </label>
              <label>
                HSN description
                <HsnDescription code={hsn} />
              </label>
              {jobWork && (
                <>
                  <label>
                    <span className="req">Delivery HSN code</span>
                    <span className="small"> (the goods code, used on the delivery challan and e-way bill)</span>
                    <Locked on={locked("delivery_hsn")}>
                      <HsnPicker value={deliveryHsn} onChange={setDeliveryHsn} />
                    </Locked>
                    <RequestAdditionLink kind="hsn" />
                  </label>
                  <label>
                    Delivery HSN description
                    <HsnDescription code={deliveryHsn} />
                  </label>
                  <label>
                    Delivery Description
                    <span className="small"> (the goods&apos; name on the delivery challan and e-way bill; blank: the item name)</span>
                    <input
                      value={deliveryShown}
                      maxLength={200}
                      onChange={(e) => {
                        setDeliveryOwn(true);
                        setDeliveryText(e.target.value);
                      }}
                    />
                  </label>
                </>
              )}
              <label>
                <span className="req">Default unit of measure</span>
                <Locked on={locked("stock_unit")}>
                <Combobox
                  required
                  value={stock}
                  placeholder="Type to search units…"
                  options={units
                    .filter((u: Unit) => u.is_active || String(u.id) === stock)
                    .map((u) => ({ value: String(u.id), label: unitLabel(u) }))}
                  onChange={setStock}
                  create={newUnit}
                />
                </Locked>
              </label>
                <label>
                  <span className="req">Brand</span>
                  <Combobox
                    required
                    value={brand}
                    placeholder="Type to search brands…"
                    options={brands
                      .filter((b) => b.is_active || String(b.id) === brand)
                      .map((b) => ({ value: String(b.id), label: b.name }))}
                    onChange={setBrand}
                    create={newBrand}
                  />
                </label>
                <label>
                  Origin
                  <Combobox
                    value={origin}
                    placeholder="Not Applicable (type to search origins…)"
                    options={origins
                      .filter((o) => o.is_active || String(o.id) === origin)
                      .map((o) => ({ value: String(o.id), label: o.name }))}
                    onChange={setOrigin}
                    create={newOrigin}
                  />
                </label>
            </div>
          </div>
        </Section>
        )}
        <Section title="What This Item Is For">
          <div className="item-cols by-row">
            <fieldset className="item-checks">
              <legend>Main Fulfilment</legend>
              {[...REQUEST_TYPES, ["", "None"] as [string, string]].map(([value, label]) => (
                <label key={value || "none"} className="check">
                  <input type="radio" name="main-fulfilment" checked={requestType === value} onChange={() => setRequestType(value)} />
                  {label}
                </label>
              ))}
              <p className="small">How a shortage is filled where the item is bought or made. It opens the sections below that the item needs; a new branch line under "Stock And Planning" starts with it.</p>
            </fieldset>
            <fieldset className="item-checks">
              <legend>Used For</legend>
              <label className="check">
                <input type="checkbox" checked={allowSales} onChange={(e) => setAllowSales(e.target.checked)} />
                Allow Sales
              </label>
              <label className="check">
                <input type="checkbox" checked={allowPurchase} onChange={(e) => setAllowPurchase(e.target.checked)} />
                Allow Purchase
              </label>
              <label className="check">
                <Locked on={locked("maintain_stock")}>
                  <input type="checkbox" checked={stocked} onChange={(e) => setStocked(e.target.checked)} />
                  Maintain Stock
                </Locked>
              </label>
              <p className="small">"Maintain Stock" says whether stock of this item is kept, goods or service.</p>
            </fieldset>
          </div>
        </Section>
        {true && (
        <Section>
          <label>
            Notes
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </Section>
        )}
        </ItemFold>
        <ItemFold k="certifications" tab={sections} folds={folds}>
          <Section>
            <div className="cert-ticks">
              {certsShown.map((c) => (
                <label key={c.id} className="check">
                  <input
                    type="checkbox"
                    checked={certs.includes(c.id)}
                    onChange={(e) => setCerts(e.target.checked ? [...certs, c.id] : certs.filter((x) => x !== c.id))}
                  />
                  {c.name}
                </label>
              ))}
              {certsShown.length === 0 && <p className="small">No certifications yet: add them in Masters › Certifications.</p>}
            </div>
          </Section>
        </ItemFold>
        {/* The item's stock, also on the form (Sidharth, 2026-12-21: opens items in Edit). */}
        {it && it.maintain_stock && props.companyId && <ItemInventory companyId={props.companyId} itemId={it.id} open={false} />}
        <ItemFold k="purchase" tab={sections} folds={folds} off={offWhy.purchase}>
          <Section>
            <div className="item-fields">
              <div className="item-cols wide by-row">
                <label>
                  Preferred Supplier
                  <Combobox
                    value={supplier}
                    onChange={setSupplier}
                    empty="None"
                    placeholder="Type to search suppliers…"
                    create={newSupplier}
                    onType={typeSupplier}
                    options={suppliers.map((x) => ({ value: String(x.id), label: x.vendor_number ? `${x.name} (${x.vendor_number})` : x.name }))}
                  />
                  <Hint>The stock check buys a shortage from this supplier, at its Supplier Prices.</Hint>
                </label>
                <label>
                  Lead Time In Days
                  <input className="num" inputMode="numeric" value={leadTime} onChange={(e) => setLeadTime(e.target.value)} />
                  <Hint>The supplier's delivery time.</Hint>
                </label>
                <label>
                  Default Purchase Unit
                  <Combobox value={buyUnit} onChange={setBuyUnit} empty="Same as the stock unit" options={unitChoices} />
                </label>
                <label>
                  TDS Section
                  <TdsSectionPicker value={tdsSection} onChange={setTdsSection} empty={type === "service" ? "None" : "None: 194Q when the company deducts it"} />
                  <Hint>e.g. 194C for an Annual Maintenance (AMC). Goods usually leave it empty.</Hint>
                </label>
              </div>
              <label className="wide">
                Purchase Description
                <textarea rows={5} maxLength={5000} value={buyText} onChange={(e) => setBuyText(e.target.value)} />
                <Hint>The wording suppliers see for this item on purchase orders. Plain text: on print it shows smaller, under the item name.</Hint>
              </label>
              <div className="item-switches wide">
                <label className="check">
                  <input type="checkbox" checked={noPurchaserCommission} onChange={(e) => setNoPurchaserCommission(e.target.checked)} />
                  No Commission to Purchaser
                </label>
                {type === "service" && (
                  <label className="check">
                    <input type="checkbox" checked={purchaseCharge} onChange={(e) => setPurchaseCharge(e.target.checked)} />
                    Use as Purchase Charge
                  </label>
                )}
                {type === "service" && purchaseCharge && (
                  <label>
                    Add to Stock Cost
                    <Combobox value={addToStock} onChange={setAddToStock} options={STOCK_COST.map(([value, label]) => ({ value, label }))} />
                  </label>
                )}
              </div>
              {type === "service" && (
                <div className="item-cols wide by-row">
                    <label>
                      Reverse Charge
                      <Combobox value={reverseCharge} onChange={setReverseCharge} empty="No" options={REVERSE_CHARGES.filter(([v]) => v).map(([value, label]) => ({ value, label }))} />
                      <Hint>
                        Whether we pay this service's GST to the government instead of the supplier: goods transport (unless the transporter charges GST himself),
                        legal fees, security services from a non-company, services bought from abroad.
                      </Hint>
                    </label>
                    {reverseCharge && (
                      <label>
                        Reverse Charge Input Credit
                        <Combobox
                          value={rcmCredit}
                          onChange={setRcmCredit}
                          options={[
                            { value: "yes", label: "Can be claimed" },
                            { value: "no", label: "Cannot be claimed (add to cost)" },
                          ]}
                        />
                        <Hint>When it cannot be claimed, the GST paid is added to the expense.</Hint>
                      </label>
                    )}
                </div>
              )}
            </div>
          </Section>
          <Section title="Supplier Names">
            <p className="small">The name and code a supplier uses for this item. They show on that party's Products tab and print on its documents. A party's code can belong to only one item.</p>
            {namesOf("Supplier").length > 0 && (
              <table className="grid">
                <thead>
                  <tr>
                    <th>Supplier</th>
                    <th>Their Item Name</th>
                    <th>Their Item Code</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {namesOf("Supplier").map((r) => (
                    <tr key={r.party}>
                      <td>{parties.find((x) => x.id === r.party)?.name ?? r.party_name}</td>
                      <td>
                        <input aria-label="Their item name" maxLength={120} value={r.name} onChange={(e) => setPartyName(r.party, { name: e.target.value })} />
                      </td>
                      <td>
                        <input aria-label="Their item code" maxLength={40} value={r.code} onChange={(e) => setPartyName(r.party, { code: e.target.value })} />
                      </td>
                      <td>
                        <button type="button" className="link danger" onClick={() => setNames(names.filter((x) => x.party !== r.party))}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <label>
              Add Supplier
              <Combobox
                value=""
                placeholder="Type to search suppliers…"
                ariaLabel="Add supplier"
                create={newSupplier}
                    onType={typeParty}
                options={parties
                  .filter((x) => x.vendor_number && !names.some((n) => n.party === x.id))
                  .map((x) => ({ value: String(x.id), label: x.name }))}
                onChange={(v) => {
                  const id = Number(v);
                  if (id) setNames([...names, { party: id, name: "", code: "" }]);
                }}
              />
            </label>
          </Section>
          <Section title="Supplier Prices">
              {props.copyOf ? (
                <label className="tick">
                  <input type="checkbox" checked={copyPrices} onChange={(e) => setCopyPrices(e.target.checked)} />
                  Copy supplier prices ({copySource.length} {copySource.length === 1 ? "line" : "lines"} from {props.copyOf.name})
                </label>
              ) : !it || suppPrices === null ? (
                <p className="small">Save the item first; then add the rates a supplier charges for it here.</p>
              ) : (
                <>
                  <p className="small">
                    What a supplier charges for this item, from a date and a quantity. Where a supplier has any price for this
                    item, only those are used for it; its price list covers the other items. The same lines show under that
                    supplier's "Item Prices". Rates are before GST.
                  </p>
                  <PriceTable rows={suppPrices} onChange={setSuppPrices} by="supplier" item={it} asLines resetKey={it.id} />
                </>
              )}
          </Section>
        </ItemFold>
        <ItemFold k="sales" tab={sections} folds={folds} off={offWhy.sales}>
          <Section>
            <div className="item-fields">
              <div className="item-cols wide">
                <label>
                  Default Sales Unit
                  <Combobox value={salesUnit} onChange={setSalesUnit} empty="Same as the stock unit" options={unitChoices} />
                </label>
              </div>
              <label className="wide">
                Sales Description
                <textarea rows={5} maxLength={5000} value={salesText} onChange={(e) => setSalesText(e.target.value)} />
                <Hint>The wording customers see for this item on quotations, orders and sales bills. Plain text: on print it shows smaller, under the item name.</Hint>
              </label>
              <label className="wide">
                Export Description
                <textarea rows={2} maxLength={5000} value={exportText} onChange={(e) => setExportText(e.target.value)} />
                <Hint>The wording for customs on export invoices and packing lists, e.g. "Indian Black Tea (Assam CTC) in 2 g paper tubes". Blank: the sales name.</Hint>
              </label>
              <div className="item-switches wide">
                <label className="check">
                  <input type="checkbox" checked={offerAll} onChange={(e) => setOfferAll(e.target.checked)} />
                  Offer to All
                </label>
                <label className="check">
                  <input type="checkbox" checked={noSalesmanCommission} onChange={(e) => setNoSalesmanCommission(e.target.checked)} />
                  No Commission to Salesman
                </label>
                <label className="check">
                  <input type="checkbox" checked={noInvoiceDiscount} onChange={(e) => setNoInvoiceDiscount(e.target.checked)} />
                  No Invoice Discount
                </label>
                {type === "service" && (
                  <label className="check">
                    <input type="checkbox" checked={salesCharge} onChange={(e) => setSalesCharge(e.target.checked)} />
                    Use as Sales Charge
                  </label>
                )}
              </div>
            </div>
          </Section>
        {requestType !== "customer_provided" && (
          <Section title="Stock Owner">
            <div className="item-fields">
              <div className="item-cols wide">
                <label>
                  Stock Report Customer
                  <Combobox
                    value={reportTo}
                    onChange={setReportTo}
                    empty="None: our own item"
                    placeholder="Type to search customers…"
                    create={newCustomer}
                    onType={typeReportCustomer}
                    options={reportCustomers.map((x) => ({ value: String(x.id), label: x.customer_number ? `${x.name} (${x.customer_number})` : x.name }))}
                  />
                  <Hint>The customer this item is packed for (white label). Their "Customer Item Stock Report" lists it. Nothing in buying, costing or sales changes.</Hint>
                </label>
              </div>
            </div>
          </Section>
        )}
          {requestType === "purchase_customer" && (
            <Section title="Sale And CA Stock">
              <div className="item-fields">
                <div className="item-cols wide">
                  <label>
                    <span className="req">Customer's Own Item (CA Item)</span>
                    <Combobox
                      ariaLabel="Customer's Own Item (CA Item)"
                      value={heldAs}
                      onChange={setHeldAs}
                      placeholder="Type to search the customers' own items…"
                      onType={typeTheirItem}
                      options={theirItems.map((x) => ({
                        value: String(x.id),
                        label: `${x.name} · ${x.item_number}`,
                        hint: x.customer_name ?? undefined,
                      }))}
                    />
                    <Hint>
                      We buy this item for the customer, bill it and keep their share at our factory as their own stock (CA Stock). Pick their own item (Main Fulfilment "Customer Provided", same stock unit). Anything bought over the order stays our own stock for later sale. Bag labels and prints show both codes.
                    </Hint>
                  </label>
                </div>
                <div className="item-cols wide">
                  <label>
                    Customer
                    <input readOnly disabled value={heldAs ? (theirItems.find((x) => String(x.id) === heldAs)?.customer_name ?? from?.customer_item_customer ?? "") : ""} />
                    <Hint>Comes from the CA Item.</Hint>
                  </label>
                </div>
              </div>
            </Section>
          )}
          <Section title="Customer Names">
            <p className="small">The name and code a customer uses for this item. They show on that party's Products tab and print on its documents. A party's code can belong to only one item.</p>
            {namesOf("Customer").length > 0 && (
              <table className="grid">
                <thead>
                  <tr>
                    <th>Customer</th>
                    <th>Their Item Name</th>
                    <th>Their Item Code</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {namesOf("Customer").map((r) => (
                    <tr key={r.party}>
                      <td>{parties.find((x) => x.id === r.party)?.name ?? r.party_name}</td>
                      <td>
                        <input aria-label="Their item name" maxLength={120} value={r.name} onChange={(e) => setPartyName(r.party, { name: e.target.value })} />
                      </td>
                      <td>
                        <input aria-label="Their item code" maxLength={40} value={r.code} onChange={(e) => setPartyName(r.party, { code: e.target.value })} />
                      </td>
                      <td>
                        <button type="button" className="link danger" onClick={() => setNames(names.filter((x) => x.party !== r.party))}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <label>
              Add Customer
              <Combobox
                value=""
                placeholder="Type to search customers…"
                ariaLabel="Add customer"
                create={newCustomer}
                    onType={typeParty}
                options={parties
                  .filter((x) => x.customer_number && !names.some((n) => n.party === x.id))
                  .map((x) => ({ value: String(x.id), label: x.name }))}
                onChange={(v) => {
                  const id = Number(v);
                  if (id) setNames([...names, { party: id, name: "", code: "" }]);
                }}
              />
            </label>
          </Section>
          <Section title="Customer Prices">
              {!it || custPrices === null ? (
                <p className="small">Save the item first; then add the rates a customer pays for it here.</p>
              ) : (
                <>
                  <p className="small">
                    What a customer pays for this item, from a date and a quantity. Where a customer has any price for this
                    item, only those are used for it; its price list covers the other items. The same lines show under that
                    customer's "Item Prices". Rates are before GST.
                  </p>
                  <PriceTable rows={custPrices} onChange={setCustPrices} by="customer" item={it} asLines resetKey={it.id} />
                </>
              )}
          </Section>
        </ItemFold>
        <ItemFold k="manufacturing" tab={sections} folds={folds} off={offWhy.manufacturing}>
          <Section title="Pack Details">
            <p className="small">Printed on the Work Order.</p>
            <div className="item-cols wide">
              <label>
                Batch No
                <input maxLength={60} value={batchNo} onChange={(e) => setBatchNo(e.target.value)} />
              </label>
              <label>
                Best Before
                <input className="num" inputMode="numeric" value={bestBefore} onChange={(e) => setBestBefore(e.target.value)} />
                <Hint>Counted from the manufacturing date.</Hint>
              </label>
              <label>
                Best Before In
                <Combobox
                  value={bestBeforeUnit}
                  onChange={setBestBeforeUnit}
                  options={[
                    { value: "days", label: "Days" },
                    { value: "months", label: "Months" },
                  ]}
                />
              </label>
              <label>
                MRP (₹)
                <input className="num" inputMode="decimal" value={mrp} onChange={(e) => setMrp(e.target.value)} />
              </label>
              <label>
                USP
                <input maxLength={60} placeholder="Rs. 1.65/g" value={usp} onChange={(e) => setUsp(e.target.value)} />
                <Hint>Unit Selling Price, printed as typed.</Hint>
              </label>
              <label>
                Retention Sample Qty
                <input className="num" inputMode="decimal" value={retention} onChange={(e) => setRetention(e.target.value)} />
                <Hint>In the default unit. A Manufacturing Order made for a shortage adds it when the item has no Max Stock or Min Order Qty.</Hint>
              </label>
            </div>
          </Section>
          {it ? <ItemBoms item={it.id} canEdit /> : <p className="small">Save the item first; then make its Bill Of Materials.</p>}
        </ItemFold>
        <ItemFold k="customer-provided" tab={sections} folds={folds} off={offWhy.cp}>
          <Section>
            <div className="item-fields">
              <div className="item-cols wide">
                  <label>
                    <span className="req">Customer</span>
                    <Combobox
                      value={owner}
                      onChange={setOwner}
                      placeholder="Type to search customers…"
                      create={newCustomer}
                    onType={typeCustomer}
                      options={customers.map((x) => ({ value: String(x.id), label: x.customer_number ? `${x.name} (${x.customer_number})` : x.name }))}
                    />
                    <Hint>Whose goods these are: counted, never valued. Every BOM, Manufacturing Order and Stock Receipt or Delivery takes the customer from here.</Hint>
                  </label>
              </div>
            </div>
          </Section>
        </ItemFold>
        <ItemFold k="gst" tab={sections} folds={folds}>
        {true && (
          <Section>
            <p className="small">
              When the law changes, click "Add rate" and give the new rate and the date it starts. Keep the old rows: bills
              take the rate in force on the bill date.
            </p>
            {rateInUse && (
              <p className="small">
                The item is in use{entriesUntil ? `, with entries up to ${showDate(entriesUntil)}` : ""}, so only an Owner can change its rates
                {entriesUntil ? `, and only from ${showDate(nextFree ?? entriesUntil)} on: rates those entries took are locked. A new rate may be backdated to any day after the last entry.` : "."}
              </p>
            )}
            {rates.length > 0 && (
              <table className="grid">
                <thead>
                  <tr>
                    <th><span className="req">From</span></th>
                    <th className="num"><span className="req">GST Rate (%)</span></th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rates.map((r, i) => {
                    const status = r.valid_from > todayIso ? "Starts later" : r.valid_from === rateToday(rates.filter((o) => o.valid_from && o.rate))?.valid_from ? "In force today" : rateInUse ? "Used on entries" : "Earlier rate";
                    if (rateFixed(r))
                      return (
                        <tr key={i} className="locked-row">
                          <td>{showDate(r.valid_from)} 🔒</td>
                          <td className="num">{plain(r.rate)} 🔒</td>
                          <td className="small">{status}</td>
                          <td />
                        </tr>
                      );
                    if (r.saved && !r.open)
                      return (
                        <tr key={i}>
                          <td>{showDate(r.valid_from)}</td>
                          <td className="num">{plain(r.rate)}</td>
                          <td className="small">{status}</td>
                          <td className="row-actions">
                            <button type="button" className="link" onClick={() => setRate(i, { open: true })}>
                              Edit
                            </button>
                          </td>
                        </tr>
                      );
                    return (
                      <tr key={i} className="sel">
                        <td>
                          <input required type="date" aria-label="From" min={rateInUse ? nextFree : undefined} value={r.valid_from} onChange={(e) => setRate(i, { valid_from: e.target.value })} />
                        </td>
                        <td>
                          <Combobox
                            required
                            ariaLabel="GST rate (%)"
                            placeholder="Type to search rates…"
                            value={r.rate}
                            options={rateOptions(r.rate)}
                            onChange={(v) => setRate(i, { rate: v })}
                          />
                        </td>
                        <td />
                        <td className="row-actions">
                          {r.valid_from && r.rate && (
                            <button type="button" className="link" onClick={() => setRate(i, { saved: true, open: false })}>
                              Done
                            </button>
                          )}
                          <button type="button" className="link danger" onClick={() => setRates(rates.filter((_, j) => j !== i))}>
                            Remove
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            <div>
              {(!rateInUse || props.owner) && (
                <button type="button" className="link" onClick={() => setRates([...rates, { valid_from: "", rate: "" }])}>
                  Add rate
                </button>
              )}{" "}
              <RequestAdditionLink kind="gst_rate" label="Rate not in the list? Request Addition" />
            </div>
          </Section>
        )}
        </ItemFold>
        <ItemFold k="stock" tab={sections} folds={folds} off={offWhy.stock}>
          <Section title="Batches">
            <div className="item-switches">
              <label className="check">
                <Locked on={locked("batch_tracked")}>
                  <input type="checkbox" checked={batches} onChange={(e) => setBatches(e.target.checked)} />
                  Track Batches
                </Locked>
              </label>
              <label className="check">
                <input type="checkbox" checked={qc} disabled={!props.owner} onChange={(e) => setQc(e.target.checked)} />
                Quality Check on Receipt
              </label>
              {qc && (
                <label>
                  Check List
                  {props.owner ? (
                    <Combobox
                      value={qcList}
                      onChange={setQcList}
                      empty={groupCheckList ? `From Item Group: ${groupCheckList}` : "From its Item Group (none set yet)"}
                      options={checkListOptions(checkLists, qcList)}
                    />
                  ) : (
                    <input readOnly value={from?.qc_check_list_name || (groupCheckList ? `From Item Group: ${groupCheckList}` : "None set yet")} />
                  )}
                  <Hint>Leave empty to use the Item Group's list; pick one to use the item's own (Masters › Quality Check Lists).</Hint>
                </label>
              )}
              <p className="small">
                "Track Batches" asks for the batch number and expiry on every receipt and issue. "Quality Check on Receipt" keeps new batches in
                Quarantine until they are checked; only an Owner changes it.
              </p>
            </div>
          </Section>
          <Section title="Planning">
            <div className="item-cols wide">
              <label>
                Minimum Order Qty
                <input className="num" inputMode="decimal" value={minOrder} onChange={(e) => setMinOrder(e.target.value)} />
                <Hint>Suggested purchases and manufacturing orders are rounded up to this. In the item's default unit.</Hint>
              </label>
            </div>
          </Section>
          <Section title="By Branch">
            {!stocked ? (
              <p className="small">The item keeps no stock, so it has no stock planning.</p>
            ) : (
              <>
                {plans.length > 0 && (
                  <div className="table-scroll">
                    <table className="grid">
                      <thead>
                        <tr>
                          <th>Branch</th>
                          <th>Fulfilment</th>
                          <th>Transfer From</th>
                          <th className="num">Safety Stock</th>
                          <th className="num">Max Stock</th>
                          <th className="num">Transfer Days</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {plans.map((p, k) => {
                          const branch = planBranches.find((b) => String(b.id) === p.branch);
                          const fromBranch = planBranches.find((b) => String(b.id) === p.transfer_from);
                          const qty = (v: string) => (v.trim() === "" ? "—" : v);
                          return (
                            <tr key={k} className={planEditing === k ? "sel" : ""}>
                              <td>
                                <b>{branch ? branchLabel(branch) : "New branch"}</b>
                              </td>
                              <td>{p.fulfilment ? fulfilmentLabel(p.fulfilment) : "—"}</td>
                              <td>{p.fulfilment === "transfer" && fromBranch ? fromBranch.name : "—"}</td>
                              <td className="num">{qty(p.safety_qty)}</td>
                              <td className="num">{qty(p.order_up_to)}</td>
                              <td className="num">{p.fulfilment === "transfer" && p.transfer_days ? p.transfer_days : "—"}</td>
                              <td className="row-actions">
                                <button type="button" className="link" onClick={() => startPlanEdit(k)}>
                                  Edit
                                </button>
                                <button type="button" className="link danger" onClick={() => removePlan(k)}>
                                  Remove
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
                {planEditing !== null && plans[planEditing] && (() => {
                  const k = planEditing;
                  const p = plans[k];
                  const company = planBranches.find((b) => String(b.id) === p.branch)?.company;
                  return (
                    <div className="address-card unit-edit">
                      <h4>{planBackup ? "Edit Branch" : "Add Branch"}</h4>
                      <div className="row">
                        <label>
                          <span className="req">Branch</span>
                          <Combobox
                            required
                            value={p.branch}
                            ariaLabel="Branch"
                            onChange={(v) => setPlan(k, { branch: v, transfer_from: "" })}
                            options={planBranches
                              .filter((b) => (b.is_active || String(b.id) === p.branch) && !plans.some((q, j) => j !== k && q.branch === String(b.id)))
                              .map((b) => ({ value: String(b.id), label: branchLabel(b) }))}
                          />
                        </label>
                        <label>
                          <span className="req">Fulfilment</span>
                          <Combobox
                            required
                            value={p.fulfilment}
                            ariaLabel="Fulfilment"
                            onChange={(v) => setPlan(k, { fulfilment: v })}
                            options={FULFILMENTS.map(([value, label]) => ({ value, label }))}
                          />
                        </label>
                        {p.fulfilment === "transfer" && (
                          <label>
                            <span className="req">Transfer From</span>
                            <Combobox
                              required
                              value={p.transfer_from}
                              ariaLabel="Transfer from"
                              onChange={(v) => setPlan(k, { transfer_from: v })}
                              options={planBranches
                                .filter((b) => b.company === company && String(b.id) !== p.branch && (b.is_active || String(b.id) === p.transfer_from))
                                .map((b) => ({ value: String(b.id), label: b.name }))}
                            />
                          </label>
                        )}
                      </div>
                      <div className="row">
                        <label>
                          <span className="req">Safety Stock</span>
                          <input required className="num" inputMode="decimal" aria-label="Safety stock" value={p.safety_qty} onChange={(e) => setPlan(k, { safety_qty: e.target.value })} />
                        </label>
                        <label>
                          Max Stock
                          <input className="num" inputMode="decimal" aria-label="Max stock" value={p.order_up_to} onChange={(e) => setPlan(k, { order_up_to: e.target.value })} />
                        </label>
                        {p.fulfilment === "transfer" && (
                          <label>
                            Transfer Days
                            <input className="num" inputMode="numeric" aria-label="Transfer days" value={p.transfer_days} onChange={(e) => setPlan(k, { transfer_days: e.target.value })} />
                          </label>
                        )}
                      </div>
                      <ErrorNote error={planError} />
                      <div className="buttons">
                        <button type="button" onClick={finishPlanEdit}>
                          Done
                        </button>
                        <button type="button" className="link" onClick={cancelPlanEdit}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  );
                })()}
                <p>
                  {planEditing === null && (
                    <button type="button" className="link" onClick={addPlan}>
                      Add branch
                    </button>
                  )}{" "}
                  <span className="small">A branch not listed is not checked for this item. "Done" keeps the line; "Save" at the top saves the item.</span>
                </p>
                <p className="small">
                  Fulfilment per branch: Purchase, Manufacture, Transfer (from another branch of the same company) or Customer Provided. A transfer branch's shortage is added to what
                  the branch it comes from needs. "Max Stock" is the level a refill brings the stock back to; left empty, a refill goes up to the safety stock. Quantities are in the
                  item's default unit{stockName ? `, ${stockName}` : ""}.
                </p>
              </>
            )}
          </Section>
        </ItemFold>
        <ItemFold k="units" tab={sections} folds={folds}>
        {true && (
        <Section>
          <p className="small">
            The stock unit is added for you. For every other unit say how many of which unit it contains; "= {stockName || "stock unit"}" is
            worked out from that.
          </p>
          {locked("units") && (
            <p className="small">
              The item is in use: the units already listed keep their unit and contents (padlock), but more units can be added, and sizes,
              weights, barcodes and "Used For" stay open.
            </p>
          )}
          {rows.length > 0 && (
            <div className="table-scroll">
              <table className="grid unit-lines">
                <thead>
                  <tr>
                    <th>Unit</th>
                    <th>Contains</th>
                    <th className="num">= {stockName || "Stock unit"}</th>
                    <th>Size (Cm)</th>
                    <th className="num">Net Kg</th>
                    <th className="num">Gross Kg</th>
                    <th>Barcode</th>
                    <th>Used For</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => {
                    const isStock = r.unit !== "" && r.unit === stock;
                    return (
                      <tr key={i} className={editing === i ? "sel" : ""}>
                        <td>
                          <b>{r.unit ? unitName(r.unit) : "New unit"}</b>
                          {isStock && <span className="pill"> Stock unit</span>}
                        </td>
                        <td>{isStock || !r.contains_unit ? "—" : `${r.contains_qty} ${unitName(r.contains_unit)}`}</td>
                        <td className="num">{r.unit && fac.has(r.unit) ? Number(fac.get(r.unit)!.toFixed(6)) : "—"}</td>
                        <td>{r.length_cm && r.breadth_cm && r.height_cm ? `${r.length_cm}×${r.breadth_cm}×${r.height_cm}` : "—"}</td>
                        <td className="num">{r.net_kg || "—"}</td>
                        <td className="num">{r.gross_kg || "—"}</td>
                        <td>{r.barcode || "—"}</td>
                        <td>
                          {r.used_for.map((c) => (
                            <span key={c} className="pill on">
                              {usedLabel(c)}
                            </span>
                          ))}
                        </td>
                        <td className="row-actions">
                          <button type="button" className="link" onClick={() => startEdit(i)}>
                            Edit
                          </button>
                          {!isStock && !unitKept(r.unit) && (
                            <button type="button" className="link danger" onClick={() => removeUnit(i)}>
                              Remove
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {editing !== null && rows[editing] && (() => {
            const i = editing;
            const r = rows[i];
            const isStock = r.unit !== "" && r.unit === stock;
            return (
              <div className="address-card unit-edit">
                <h4>{editBackup ? `Edit Unit${r.unit ? `: ${unitName(r.unit)}` : ""}` : "Add Unit"}</h4>
                  <Locked on={!!editBackup && unitKept(editBackup.unit)}>
                  <div className="row">
                    <label>
                      <span className="req">Unit</span>
                      <Combobox
                        required
                        value={r.unit}
                        placeholder="Type to search units…"
                        options={offered(r.unit).map((u) => ({ value: String(u.id), label: unitLabel(u) }))}
                        create={newUnit}
                        onChange={(v) => {
                          const picked = units.find((u) => String(u.id) === v);
                          setRow(i, { unit: v, whole_numbers: picked ? picked.whole_numbers : true });
                        }}
                      />
                    </label>
                    {!isStock && (
                      <label>
                        <span className="req">Contains how many</span>
                        <input required inputMode="decimal" value={r.contains_qty} onChange={(e) => setRow(i, { contains_qty: e.target.value })} />
                      </label>
                    )}
                    {!isStock && (
                      <label>
                        <span className="req">Of</span>
                        <Combobox
                          required
                          value={r.contains_unit}
                          onChange={(v) => setRow(i, { contains_unit: v })}
                          empty="Choose…"
                          options={[stock, ...rows.map((x) => x.unit)]
                            .filter((id, k, all) => id && id !== r.unit && all.indexOf(id) === k)
                            .map((id) => ({ value: id, label: unitName(id) }))}
                        />
                      </label>
                    )}
                  </div>
                  </Locked>
                  <p className="small">
                    {isStock
                      ? "This is the stock unit."
                      : r.unit && fac.has(r.unit)
                        ? `One ${unitName(r.unit)} = ${Number(fac.get(r.unit)!.toFixed(6))} ${stockName || "stock units"}`
                        : "Fill in how many of which unit it contains."}
                  </p>
                  <div className="row">
                    {(
                      [
                        ["length_cm", "Length (cm)"],
                        ["breadth_cm", "Breadth (cm)"],
                        ["height_cm", "Height (cm)"],
                      ] as const
                    ).map(([k, label]) => (
                      <label key={k}>
                        {label}
                        <input inputMode="decimal" value={r[k]} onChange={(e) => setRow(i, { [k]: e.target.value })} />
                      </label>
                    ))}
                  </div>
                  <div className="row">
                    <label>
                      Net weight (kg)
                      <input inputMode="decimal" value={r.net_kg} onChange={(e) => setRow(i, { net_kg: e.target.value })} />
                    </label>
                    <label>
                      Gross weight (kg)
                      <input inputMode="decimal" value={r.gross_kg} onChange={(e) => setRow(i, { gross_kg: e.target.value })} />
                    </label>
                    <label>
                      Barcode
                      <input value={r.barcode} maxLength={30} onChange={(e) => setRow(i, { barcode: e.target.value })} />
                    </label>
                  </div>
                  <div className="checks">
                    <label className="check">
                      <input type="checkbox" checked={r.whole_numbers} onChange={(e) => setRow(i, { whole_numbers: e.target.checked })} />
                      Whole numbers only
                    </label>
                    <span className="small">Used for:</span>
                    {USED_FOR.map(([code, label]) => (
                      <label key={code} className="check">
                        <input type="checkbox" checked={r.used_for.includes(code)} onChange={(e) => toggleUsed(i, code, e.target.checked)} />
                        {label}
                      </label>
                    ))}
                  </div>
                <ErrorNote error={unitError} />
                <div className="buttons">
                  <button type="button" onClick={finishEdit}>
                    Done
                  </button>
                  <button type="button" className="link" onClick={cancelEdit}>
                    Cancel
                  </button>
                </div>
              </div>
            );
          })()}
          {editing === null && (
            <div>
              <button type="button" className="link" onClick={addUnit}>
                Add unit
              </button>
            </div>
          )}
        </Section>
        )}
        </ItemFold>
        <ItemFold k="accounts" tab={sections} folds={folds} off={offWhy.accounts}>
            <Section>
              {!it || accounts === null ? (
                <p className="small">Save the item first; then pick its Expense Account for each company here.</p>
              ) : (
                <ItemAccountsEditor rows={accounts} onChange={(rows: ItemAccount[]) => setAccounts(rows)} />
              )}
            </Section>
        </ItemFold>
        <ItemFold k="connections" tab={sections} folds={folds}>
        {true && (
          <Section>
            <p className="small">
              The entries that use this item (orders, receipts, invoices, BOMs, batches) are listed under "Connections" when the
              item is opened from the list, not in this form.
            </p>
          </Section>
        )}
        </ItemFold>
      <ErrorNote error={error} />
      <SaveErrorPopup error={error} fields={ITEM_FIELDS} onSection={(k) => setTab(k as ItemSection)} />
        </div>
        <div className="side-col">
          {it && props.companyId ? <SetupCheckPanel itemId={it.id} companyId={props.companyId} stamp={JSON.stringify(it)} canEdit inForm onSection={(k) => setTab(k as ItemSection)} /> : null}
          <SidePanel title="Switches">
            <div className="item-switches">
              <label className="check">
                <input type="checkbox" checked={disabled} onChange={(e) => setDisabled(e.target.checked)} />
                Disabled
              </label>
              <p className="small">The other ticks sit in the sections they belong to: Allow Sales, Allow Purchase and Maintain Stock under General; the sales ticks under Sales; the purchase ticks under Purchase.</p>
            </div>
          </SidePanel>
          {it && <ShareWith type="item" id={it.id} master />}
          <SidePanel title="Tips">
            <p className="small">A red * marks a field that must be filled in.</p>
            <p className="small">Pick an item group that has no sub-groups.</p>
          </SidePanel>
          {it && (
            <SidePanel title="Activity">
              <ChangeLog type="item" id={it.id} stamp={JSON.stringify(it)} />
            </SidePanel>
          )}
        </div>
      </form>
    </>
  );
}
