import { useEffect, useMemo, useState } from "react";
import { BatchLink } from "./BatchLink";
import { api, download } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";

/** Reports, read straight from the two ledgers (Sidharth, 2026-11-18, preview
 * mockups/reports/1-reports-preview.png). Stock: the Stock Summary (item ›
 * batch › bin, quantity and value) and the Stock Ledger of one item. */

type Branch = { id: number; name: string };
type ItemRow = { id: number; name: string; item_number: string; maintain_stock?: boolean };

type SummaryLine = { item: number; item_number: string; item_name: string; consumable?: boolean; item_group: string; brand: string; batch: string; batch_id: number | null; warehouse: string; bin: string; branch_id: number; location_id: number; unit: string; qty: string; rate: string; value: string };
type Summary = { company_name: string; as_on: string; lines: SummaryLine[]; total_value: string };

type Entry = { type: string; type_label: string; id: number; number: string; page: string };
type LedgerRow = {
  date: string;
  entry: Entry;
  cancel: boolean;
  revaluation?: boolean;
  batch: string;
  batch_id: number | null;
  place: string;
  qty_in: string;
  qty_out: string;
  value: string;
  balance_qty: string;
  balance_value: string;
};
type StockLedger = {
  company_name: string;
  item: number;
  item_number: string;
  item_name: string;
  unit: string;
  from: string | null;
  to: string;
  opening_qty: string;
  opening_value: string;
  rows: LedgerRow[];
  closing_qty: string;
  closing_value: string;
  batches: { id: number; number: string }[];
  places: { id: number; name: string }[];
};

const today = () => new Date().toISOString().slice(0, 10);
/** 1 April of the financial year the day falls in. */
const yearStart = (iso: string) => {
  const [y, m] = iso.split("-").map(Number);
  return `${m >= 4 ? y : y - 1}-04-01`;
};
export const dmy = (iso: string | null) => (iso ? iso.split("-").reverse().join("-") : "");
export const rupees = (v: string) =>
  Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const qty = (v: string) =>
  v === "" ? "" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 6 });

/** The query of the address after "?", e.g. ?item=3. */
function hashParam(key: string): string {
  const query = window.location.hash.split("?")[1] ?? "";
  return new URLSearchParams(query).get(key) ?? "";
}

function useBranches(companyId: number) {
  const [branches, setBranches] = useState<Branch[]>([]);
  useEffect(() => {
    api<{ branches: Branch[] }>(`v1/companies/${companyId}/`).then((d) => setBranches(d.branches ?? []));
  }, [companyId]);
  return branches;
}

function useItems(chosen: string) {
  // The items that keep stock, asked from the server as the person types
  // (ItemSearch.ts): the whole catalogue is 12,457 items on staging.
  return useItemSearch<ItemRow>("v1/items/?maintain_stock=1", [chosen]);
}

/** Opens the entry a report row came from, in a new tab. */
export function EntryLink({ companyId, entry }: { companyId: number; entry: Entry }) {
  if (!entry.page) return <>{entry.number}</>;
  const href = `#/companies/${companyId}/${entry.page}?view=${entry.id}`;
  return (
    <a
      href={href}
      title={`Open ${entry.type_label} ${entry.number}`}
      onClick={(e) => {
        e.preventDefault();
        openTab(href);
      }}
    >
      {entry.number}
    </a>
  );
}

/** Does every word typed in a column's box appear in the cell (capitals ignored)? */
const matches = (text: string, typed: string) =>
  typed
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((w) => text.toLowerCase().includes(w));

const HEADINGS = ["Item No", "Item Name", "Item Group", "Brand", "Batch", "Warehouse", "Bin", "Unit", "Quantity", "Rate ₹", "Value ₹"];

/** Reports › Stock Summary: what is on hand on a day, one line per item, batch and bin, every
 * field its own column with a search box under its heading (Sidharth, 2026-11-18, preview
 * mockups/reports/3-stock-summary-flat-preview.png). The totals add up the lines shown. */
export function StockSummaryPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("Reports.114.asOn", today());
  // From the Items screen: one item only, until "Show all items".
  const [item, setItem] = useKept("Reports.116.item", hashParam("item"));
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState<unknown>("");
  const [search, setSearch] = useKept<string[]>("Reports.119.search2", []);
  useEffect(() => {
    const params = new URLSearchParams({ as_on: asOn });
    if (item) params.set("item", item);
    setError("");
    api<Summary>(`v1/companies/${companyId}/stock-summary/?${params}`).then(setData, setError);
  }, [companyId, asOn, item]);
  // The Quantity link: this line's item, batch, warehouse and bin, up to the As On date.
  const ledgerHref = (r: SummaryLine) => {
    const p = new URLSearchParams({ item: String(r.item), to: asOn, branch: String(r.branch_id), location: String(r.location_id) });
    if (r.batch_id) p.set("batch", String(r.batch_id));
    return `#/companies/${companyId}/stock-ledger?${p}`;
  };
  const cells = (r: SummaryLine) => [r.item_number, r.item_name, r.item_group, r.brand, r.batch, r.warehouse, r.bin, r.unit, qty(r.qty), r.rate ? rupees(r.rate) : "", rupees(r.value)];
  const shown = useMemo(
    () => (data?.lines ?? []).filter((r) => cells(r).every((text, i) => !search[i]?.trim() || matches(text, search[i]))),
    [data, search],
  );
  const totals = (lines: SummaryLine[]) => {
    const units = new Set(lines.map((r) => r.unit));
    const unit = units.size === 1 ? [...units][0] : "";
    return {
      unit,
      qty: unit ? qty(String(lines.reduce((t, r) => t + Number(r.qty), 0))) : "",
      value: rupees(String(lines.reduce((t, r) => t + Number(r.value), 0))),
    };
  };
  const total = totals(shown);
  const typed = search.filter((v) => v.trim()).length > 0;
  const all = data?.lines ?? [];

  // Print, PDF and Excel, each for every line ("All") or only the lines the column
  // searches show ("Filtered") (Sidharth, 2026-12-04, preview
  // mockups/stock-summary/1-group-brand-and-filtered-preview.png).
  const sheetOf = (lines: SummaryLine[]): PrintSheet["sheets"] => {
    const t = totals(lines);
    return [
      {
        title: "Stock Summary",
        columns: HEADINGS,
        rows: [...lines.map(cells), ["Total", "", "", "", "", "", "", t.unit, t.qty, "", t.value]],
        right: HEADINGS.map((_, i) => i >= 8),
        text: [0, 1, 2, 3, 4, 5, 6, 7],
      },
    ];
  };
  const scope = [data?.company_name, `As on ${dmy(asOn)}`].filter(Boolean).join(" · ");
  const searched = HEADINGS.map((h, i) => (search[i]?.trim() ? `${h} "${search[i].trim()}"` : ""))
    .filter(Boolean)
    .join(", ");
  const filteredScope = `${scope} · Filtered: ${searched}`;
  const printAll = usePrintMenu({ title: "Stock Summary", scope, load: async () => sheetOf(all) });
  const printFiltered = usePrintMenu({ title: "Stock Summary", scope: filteredScope, load: async () => sheetOf(shown) });
  const [excelError, setExcelError] = useState("");
  const excel = (lines: SummaryLine[], scopeText: string, stem: string) => () => {
    setExcelError("");
    download("v1/print/xlsx/", { title: "Stock Summary", scope: scopeText, sheets: sheetOf(lines) }, `${stem}-${today()}.xlsx`).catch((e) =>
      setExcelError((e as Error).message),
    );
  };
  const count = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "line" : "lines"}`;
  const filtered = (item: MenuItem): MenuItem =>
    !typed
      ? { ...item, disabled: true, title: "Type in a column search first" }
      : shown.length === 0
        ? { ...item, disabled: true, detail: count(0), title: "Nothing matches the column searches" }
        : { ...item, detail: count(shown.length) };
  // "Schedule Email…": every line (column searches are not kept), with a moving "as on" date (Sidharth, 2026-12-06).
  const scheduleParams = useMemo((): Record<string, string> => (item ? { item } : {}), [item]);
  const schedule = useScheduleEmail({
    report: "stock-summary",
    title: "Stock Summary",
    company: companyId,
    params: scheduleParams,
    settings: item ? "One item only" : "All items, every line",
  });
  const menuItems: MenuItem[] = [
    { label: "Print All", onClick: printAll.items[0].onClick, detail: count(all.length) },
    filtered({ label: "Print Filtered", onClick: printFiltered.items[0].onClick }),
    { label: "Download PDF All", onClick: printAll.items[1].onClick, detail: count(all.length) },
    filtered({ label: "Download PDF Filtered", onClick: printFiltered.items[1].onClick }),
    { label: "Export All to Excel", onClick: excel(all, scope, "stock-summary"), detail: count(all.length) },
    filtered({ label: "Export Filtered to Excel", onClick: excel(shown, filteredScope, "stock-summary-filtered") }),
  ];

  return (
    <section className="page">
      <PageHeader
        title="Stock Summary"
        sub={`${data?.company_name ?? ""}: what is in stock on a day, one line per item, batch and bin.${
          data ? ` ${count(all.length)}${typed ? ` · ${shown.length.toLocaleString("en-IN")} match your searches` : ""}` : ""
        }`}
        actions={
          <>
            {printAll.menu([...menuItems, schedule.item])}
            {schedule.panel}
          </>
        }
      />
      {printAll.panel}
      {printFiltered.panel}
      {excelError && <p className="error">{excelError}</p>}
      <Section title="Show">
        <div className="row report-filters">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => setAsOn(e.target.value || today())} />
          </label>
        </div>
        {item && (
          <p className="small">
            One item only.{" "}
            <button type="button" className="link" onClick={() => setItem("")}>
              Show all items
            </button>
          </p>
        )}
      </Section>
      <ErrorNote error={error} />
      {data && (
        <table className="report" data-title="Stock Summary">
          <thead>
            <tr>
              <th>Item No</th>
              <th>Item Name</th>
              <th>Item Group</th>
              <th>Brand</th>
              <th>Batch</th>
              <th>Warehouse</th>
              <th>Bin</th>
              <th>Unit</th>
              <th className="num">Quantity</th>
              <th className="num">Rate ₹</th>
              <th className="num">Value ₹</th>
            </tr>
            <ColumnSearch onSearch={setSearch} />
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr>
                <td colSpan={11} className="small">
                  {typed ? "Nothing matches the column searches." : `Nothing in stock on ${dmy(data.as_on)}.`}
                </td>
              </tr>
            )}
            {shown.map((r, n) => (
              <tr key={n}>
                <td>
                  <a
                    href={`#/items?view=${r.item}`}
                    title="Open this item in the Items master"
                    onClick={(e) => {
                      e.preventDefault();
                      openTab(`#/items?view=${r.item}`);
                    }}
                  >
                    {r.item_number}
                  </a>
                </td>
                <td>{r.item_name}{r.consumable && <> <span className="tag">Zero Value</span></>}</td>
                <td>{r.item_group}</td>
                <td>{r.brand}</td>
                <td>
                  <BatchLink id={r.batch_id} number={r.batch} />
                </td>
                <td>{r.warehouse}</td>
                <td>{r.bin}</td>
                <td>{r.unit}</td>
                <td className="num">
                  <a
                    href={ledgerHref(r)}
                    title="Open the Stock Ledger of this item, batch and bin up to the As On date"
                    onClick={(e) => {
                      e.preventDefault();
                      openTab(ledgerHref(r));
                    }}
                  >
                    {qty(r.qty)}
                  </a>
                </td>
                <td className="num">{r.rate ? rupees(r.rate) : ""}</td>
                <td className="num">{rupees(r.value)}</td>
              </tr>
            ))}
            {shown.length > 0 && (
              <tr className="report-total">
                <td>Total</td>
                <td />
                <td />
                <td />
                <td />
                <td />
                <td />
                <td>{total.unit}</td>
                <td className="num">{total.qty}</td>
                <td />
                <td className="num">{total.value}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
      {data && data.lines.length > 0 && (
        <p className="small no-print">
          Click an item number to open the item, or a quantity to open its Stock Ledger for that batch and bin. The totals add up the lines shown; the quantity total shows when they are all in one unit.
        </p>
      )}
    </section>
  );
}

/** Reports › Stock Ledger: every move of one item in a period, with the balance after each. */
export function StockLedgerPage({ companyId }: { companyId: number }) {
  const branches = useBranches(companyId);
  const [item, setItem] = useKept("Reports.241.item", hashParam("item"));
  const { items, onType } = useItems(item);
  const [to, setTo] = useKept("Reports.243.to", hashParam("to") || today());
  const [from, setFrom] = useKept("Reports.244.from", hashParam("from") || yearStart(hashParam("to") || today()));
  const [branch, setBranch] = useKept("Reports.245.branch", hashParam("branch"));
  const [batch, setBatch] = useKept("Reports.246.batch", hashParam("batch"));
  const [place, setPlace] = useKept("Reports.247.place", hashParam("location"));
  const [data, setData] = useState<StockLedger | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (!item) {
      setData(null);
      return;
    }
    const params = new URLSearchParams({ item, from, to });
    if (branch) params.set("branch", branch);
    if (batch) params.set("batch", batch);
    if (place) params.set("location", place);
    setError("");
    api<StockLedger>(`v1/companies/${companyId}/stock-ledger/?${params}`).then(setData, setError);
  }, [companyId, item, from, to, branch, batch, place]);
  const title = data ? `Stock Ledger: ${data.item_name}` : "Stock Ledger";
  const scope = useMemo(
    () =>
      [
        data?.company_name,
        `${dmy(from)} to ${dmy(to)}`,
        branches.find((b) => String(b.id) === branch)?.name,
        data?.batches.find((b) => String(b.id) === batch)?.number && `Batch ${data?.batches.find((b) => String(b.id) === batch)?.number}`,
        data?.places.find((p) => String(p.id) === place)?.name,
      ]
        .filter(Boolean)
        .join(" · "),
    [data, from, to, branch, batch, place, branches],
  );
  const printing = usePrintMenu({ title, scope });

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={data ? `${data.item_number} · stock in ${data.unit}: every move in and out, with the balance after each.` : "Pick an item to see every move in and out."}
        actions={printing.buttons}
      />
      {printing.panel}
      <Section title="Show">
        <div className="row report-filters">
          <label>
            Item
            <Combobox
              options={items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
              value={item}
              onType={onType}
              onChange={(v) => {
                setItem(v);
                setBatch("");
                setPlace("");
              }}
              placeholder="Pick an item"
              ariaLabel="Item"
            />
          </label>
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => setTo(e.target.value || today())} />
          </label>
          <label>
            Warehouse
            <Combobox
              options={branches.map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              onChange={setBranch}
              empty="All"
              ariaLabel="Warehouse"
            />
          </label>
          <label>
            Batch
            <Combobox
              options={(data?.batches ?? []).map((b) => ({ value: String(b.id), label: b.number }))}
              value={batch}
              onChange={setBatch}
              empty="All"
              ariaLabel="Batch"
            />
          </label>
          <label>
            Bin
            <Combobox
              options={(data?.places ?? []).map((p) => ({ value: String(p.id), label: p.name }))}
              value={place}
              onChange={setPlace}
              empty="All"
              ariaLabel="Bin"
            />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {data && (
        <table className="report" data-title={title}>
          <thead>
            <tr>
              <th>Date</th>
              <th>Entry</th>
              <th>Batch</th>
              <th>Bin</th>
              <th className="num">In</th>
              <th className="num">Out</th>
              <th className="num">Balance</th>
              <th className="num">Value ₹</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{dmy(data.from)}</td>
              <td>
                <i>Opening</i>
              </td>
              <td />
              <td />
              <td />
              <td />
              <td className="num">{qty(data.opening_qty)}</td>
              <td className="num">{rupees(data.opening_value)}</td>
            </tr>
            {data.rows.map((r, n) => (
              <tr key={n} className={r.cancel ? "inactive" : ""}>
                <td>{dmy(r.date)}</td>
                <td>
                  <EntryLink companyId={companyId} entry={r.entry} />
                  <span className="small">
                    {" "}
                    {r.entry.type_label}
                    {r.cancel ? " (cancelled)" : r.revaluation ? " (rate change)" : ""}
                  </span>
                </td>
                <td>
                  <BatchLink id={r.batch_id} number={r.batch} />
                </td>
                <td>{r.place}</td>
                <td className="num">{qty(r.qty_in)}</td>
                <td className="num">{qty(r.qty_out)}</td>
                <td className="num">{qty(r.balance_qty)}</td>
                <td className="num">{rupees(r.balance_value)}</td>
              </tr>
            ))}
            <tr className="report-total">
              <td>{dmy(data.to)}</td>
              <td>Closing</td>
              <td />
              <td />
              <td />
              <td />
              <td className="num">{qty(data.closing_qty)}</td>
              <td className="num">{rupees(data.closing_value)}</td>
            </tr>
          </tbody>
        </table>
      )}
      {data && data.rows.length === 0 && <p className="small">No moves in this period.</p>}
    </section>
  );
}

// Stock on the Items master (Sidharth, 2026-11-18, preview mockups/reports/2-items-stock-preview.png)

type ItemStock = {
  item: number;
  unit: string;
  qty: string;
  value: string;
  branches: { branch: number; name: string; qty: string; value: string }[];
  batches: { number: string; expiry_date: string | null; qty: string }[];
  last_received: (Entry & { date: string }) | null;
};

/** Each item's quantity in stock in the company: item id → quantity. */
export function useItemStock(companyId: number | undefined) {
  const [stock, setStock] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!companyId) return;
    api<{ items: Record<string, string> }>(`v1/companies/${companyId}/item-stock/`).then(
      (d) => setStock(d.items),
      () => setStock({}),
    );
  }, [companyId]);
  return stock;
}

/** Opens the Stock Summary of one item, down to its batches and bins, in a new tab. */
export function openItemStock(companyId: number, itemId: number) {
  openTab(`#/companies/${companyId}/stock-summary?item=${itemId}`);
}

/** The "Stock" box beside an item: quantity and value per warehouse, batches, last receipt. */
export function ItemStockBox({ companyId, itemId }: { companyId: number; itemId: number }) {
  const [s, setS] = useState<ItemStock | null>(null);
  useEffect(() => {
    setS(null);
    api<ItemStock>(`v1/companies/${companyId}/item-stock/?item=${itemId}`).then(setS, () => setS(null));
  }, [companyId, itemId]);
  if (!s) return null;
  return (
    <section className="side-panel">
      <h3>
        Stock<em>as on today</em>
      </h3>
      <div className="side-body">
        {s.branches.length === 0 ? (
          <p className="small">Nothing in stock in this company.</p>
        ) : (
          <table className="report side-table no-print">
            <thead>
              <tr>
                <th>Warehouse</th>
                <th className="num">Qty ({s.unit})</th>
                <th className="num">Value ₹</th>
              </tr>
            </thead>
            <tbody>
              {s.branches.map((b) => (
                <tr key={b.branch}>
                  <td>{b.name}</td>
                  <td className="num">{qty(b.qty)}</td>
                  <td className="num">{rupees(b.value)}</td>
                </tr>
              ))}
              {s.branches.length > 1 && (
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{qty(s.qty)}</td>
                  <td className="num">{rupees(s.value)}</td>
                </tr>
              )}
            </tbody>
          </table>
        )}
        {s.batches.length > 0 && (
          <div className="side-row">
            <span>Batches</span>
            <span>
              {s.batches
                .map((b) => `${b.number}${b.expiry_date ? `, expiry ${dmy(b.expiry_date)}` : ""} (${qty(b.qty)})`)
                .join("; ")}
            </span>
          </div>
        )}
        {s.last_received && (
          <div className="side-row">
            <span>Last received</span>
            <span>
              {dmy(s.last_received.date)}, <EntryLink companyId={companyId} entry={s.last_received} />
            </span>
          </div>
        )}
        <div className="side-buttons">
          <button type="button" className="link" onClick={() => openItemStock(companyId, itemId)}>
            Bins and batches
          </button>
          <button
            type="button"
            className="link"
            onClick={() => openTab(`#/companies/${companyId}/stock-ledger?item=${itemId}`)}
          >
            Stock Ledger
          </button>
        </div>
      </div>
    </section>
  );
}
