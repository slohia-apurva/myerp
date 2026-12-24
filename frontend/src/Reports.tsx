import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { BatchLink } from "./BatchLink";
import { api, download } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns, type Column } from "./Columns";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { Fold, openTab } from "./Master";
import { useKept } from "./Keep";
import { useNamedList } from "./NameList";
import { useScheduleEmail } from "./ReportSchedules";
import { FoldAll } from "./FoldAll";

/** Reports, read straight from the two ledgers (Sidharth, 2026-11-18, preview
 * mockups/reports/1-reports-preview.png). Stock: the Stock Summary (item ›
 * batch › bin, quantity and value) and the Stock Ledger of one item. */

type Branch = { id: number; name: string };
type ItemRow = { id: number; name: string; item_number: string; maintain_stock?: boolean };

/** Who keeps stock aside today: a manufacturing order or a sales pick list (preview 13). */
type Holder = { label: string; page: string; id: number; qty: string; bags: number };
type SummaryLine = { item: number; item_number: string; item_name: string; item_group: string; brand: string; origin?: string; batch: string; batch_id: number | null; warehouse: string; bin: string; branch_id: number; location_id: number; unit: string; qty: string; held: string; free: string; held_for: Holder[]; rate: string; value: string; company_id: number; company_abbr?: string };
type Summary = { company_name: string; all_companies?: boolean; as_on: string; holds: boolean; lines: SummaryLine[]; total_value: string };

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
  held_live: boolean;
  held: HeldRow[] | null;
  held_qty: string;
  free_qty: string;
};
/** A "Held Today" line under Closing (Sidharth, 2026-12-18, preview mockups/stock-ledger/1). */
type HeldRow = {
  date: string;
  entry: Entry;
  status: string;
  for_entry: Entry | null;
  party: string;
  batch: string;
  batch_id: number | null;
  place: string;
  bags: number;
  qty: string;
  balance_qty: string;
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

/** The columns of the Stock Summary. "Batch", "Warehouse" and "Bin" are the line columns: their
 * searches look at the batch and bin lines; the rest at the item's own line. */
const LINE_KEYS = ["batch", "warehouse", "bin"];

/** One item with its batch and bin lines, totalled. */
type ItemGroup = { item: number; first: SummaryLine; lines: SummaryLine[]; qty: string; held: string; free: string; rate: string; value: string };

const sum = (lines: SummaryLine[], key: "qty" | "held" | "free" | "value") => String(lines.reduce((t, r) => t + Number(r[key] || 0), 0));
function group(item: number, lines: SummaryLine[]): ItemGroup {
  const q = sum(lines, "qty");
  const v = sum(lines, "value");
  return { item, first: lines[0], lines, qty: q, held: sum(lines, "held"), free: sum(lines, "free"), value: v, rate: Number(q) ? String(Number(v) / Number(q)) : "" };
}
/** "Held for MO/LLP/2627/0014 · 4 bags 85.000; Pick List …" for prints. */
const heldText = (hs: Holder[]) => `Held for ${hs.map((h) => `${h.label}${h.bags ? ` · ${h.bags} ${h.bags === 1 ? "bag" : "bags"}` : ""} ${qty(h.qty)}`).join("; ")}`;

type Totals = { unit: string; qty: string; held: string; free: string; value: string };
/** A Stock Summary column: what it shows on an item's line and on a batch line, on the screen
 * and in print and Excel, and in the Total line. */
type SummaryColumn = Column<ItemGroup> & {
  /** On a batch and bin line under the item. */
  line: (g: ItemGroup, r: SummaryLine) => ReactNode;
  /** The search text of a line column on a batch and bin line. */
  lineText?: (r: SummaryLine) => string;
  /** Print and Excel: the item's line, a batch line (Excel repeats the item's own fields). */
  out: (g: ItemGroup) => string;
  outLine: (g: ItemGroup, r: SummaryLine) => string;
  /** The printed batch line, where it differs from Excel's. */
  printLine?: (g: ItemGroup, r: SummaryLine) => string;
  foot: (t: Totals) => string;
};

/** Reports › Stock Summary: what is on hand on a day, one line per item with its totals; ▸ opens
 * the item's lines per batch and bin under it, and "Expand All" opens every item (it was the
 * "Show Batches and Bins" tick until 2026-12-14; prints still follow it)
 * (Sidharth, 2026-12-14, previews mockups/stock-summary/7-stock-summary-drill-down-preview.png,
 * 8-…-print-preview.png, 9-…-excel-preview.png; it was one flat line per item, batch and bin
 * since 2026-11-18). The totals add up the lines shown. "Choose Columns…" picks and orders the
 * columns for each person, and print, PDF and Excel follow them (Sidharth, 2026-12-22). */
export function StockSummaryPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("Reports.114.asOn", today());
  // From the Items screen: one item only, opened down to its batches, until "Show all items".
  const [item, setItem] = useKept("Reports.116.item", hashParam("item"));
  const [withLines, setWithLines] = useKept("Reports.StockSummary.lines", false);
  // Items opened or closed by hand with ▸ / ▾, over what the tick says.
  const [opened, setOpened] = useState<Record<number, boolean>>({});
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState<unknown>("");
  const [search, setSearch] = useKept<string[]>("Reports.119.search3", []);
  const [heldOnly, setHeldOnly] = useKept("Reports.StockSummary.heldOnly", false);
  // "All Companies" or one company (Sidharth, 2026-12-21): with all, every company this person
  // may work in, each batch and bin line naming its company before the warehouse.
  const [allCompanies, setAllCompanies] = useKept("Reports.StockSummary.allCompanies", false);
  const [companies, setCompanies] = useState<{ id: number; name: string }[]>([]);
  useEffect(() => {
    api<{ id: number; name: string }[]>("v1/companies/").then(setCompanies, () => setCompanies([]));
  }, []);
  // Only the items of one origin, or with one certification ticked (Sidharth, 2026-12-24).
  const [origin, setOrigin] = useKept("Reports.StockSummary.origin", "");
  const [certification, setCertification] = useKept("Reports.StockSummary.certification", "");
  const { rows: origins } = useNamedList("origins");
  const { rows: certifications } = useNamedList("certifications");
  const nameOf = (list: { id: number; name: string }[], id: string) => list.find((x) => String(x.id) === id)?.name ?? "";
  useEffect(() => {
    const params = new URLSearchParams({ as_on: asOn });
    if (item) params.set("item", item);
    if (allCompanies) params.set("companies", "all");
    if (origin) params.set("origin", origin);
    if (certification) params.set("certification", certification);
    setError("");
    api<Summary>(`v1/companies/${companyId}/stock-summary/?${params}`).then(
      (d) => setData({ ...d, lines: d.lines.map((r) => (r.company_abbr ? { ...r, warehouse: `${r.company_abbr} · ${r.warehouse}` } : r)) }),
      setError,
    );
  }, [companyId, asOn, item, allCompanies, origin, certification]);
  const companyChoices = useMemo(() => [{ value: "all", label: "All Companies" }, ...companies.map((c) => ({ value: String(c.id), label: c.name }))], [companies]);
  const pickCompany = (v: string) => {
    if (v === "all") return setAllCompanies(true);
    setAllCompanies(false);
    if (v && Number(v) !== companyId) openTab(`#/companies/${v}/stock-summary`);
  };
  // The Stock Ledger up to the As On date: of one batch and bin, or of the whole item, in the
  // company the stock is in.
  const ledgerHref = (itemId: number, r: SummaryLine | undefined, inCompany: number) => {
    const p = new URLSearchParams({ item: String(itemId), to: asOn });
    if (r) {
      p.set("branch", String(r.branch_id));
      p.set("location", String(r.location_id));
      if (r.batch_id) p.set("batch", String(r.batch_id));
    }
    return `#/companies/${inCompany}/stock-ledger?${p}`;
  };
  const lineLedger = (g: ItemGroup, r: SummaryLine) => ledgerHref(g.item, r, r.company_id ?? companyId);
  // An item's whole Stock Ledger is one company's: with All Companies and stock in two, its value
  // opens the batch and bin lines instead.
  const itemCompany = (g: ItemGroup) => {
    const ids = new Set(g.lines.map((r) => r.company_id ?? companyId));
    return ids.size === 1 ? [...ids][0] : null;
  };
  const live = !!data?.holds;
  const heldQty = (v: string) => (Number(v) ? qty(v) : "");
  const money = (v: string) => (v ? rupees(v) : "");
  const isOpen = (g: ItemGroup) => lineSearch || (opened[g.item] ?? (withLines || !!item));
  const toggle = (g: ItemGroup) => setOpened({ ...opened, [g.item]: !isOpen(g) });
  const go = (href: string) => (e: React.MouseEvent) => {
    e.preventDefault();
    openTab(href);
  };
  const openLink = (g: ItemGroup, text: string, title: string) => (
    <a
      href="#"
      title={title}
      onClick={(e) => {
        e.preventDefault();
        toggle(g);
      }}
    >
      {text}
    </a>
  );
  const ledgerLink = (href: string, text: string, title: string) => (
    <a href={href} title={title} onClick={go(href)}>
      {text}
    </a>
  );
  const LINE_TITLE = "Open the Stock Ledger of this item, batch and bin up to the As On date";
  const grey = (text: string) => <span className="muted">{text}</span>;
  const many = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;
  const single = (g: ItemGroup) => (g.lines.length === 1 ? g.first : null);
  // A line column on the item's line: the one batch and bin, nothing while open, else how many.
  const lineColumn = (key: "batch" | "warehouse" | "bin", label: string, count: (g: ItemGroup) => string, show: (r: SummaryLine) => ReactNode): SummaryColumn => ({
    key,
    label,
    standard: true,
    cell: (g) => {
      const one = single(g);
      if (one) return show(one);
      return isOpen(g) ? null : grey(count(g));
    },
    line: (_g, r) => show(r),
    lineText: (r) => r[key],
    out: () => "",
    outLine: (_g, r) => r[key],
    foot: () => "",
  });
  const all: SummaryColumn[] = [
    {
      key: "item_no",
      label: "Item No",
      fixed: true,
      cell: (g) => (
        <a href={`#/items?view=${g.item}`} title="Open this item in the Items master" onClick={go(`#/items?view=${g.item}`)}>
          {g.first.item_number}
        </a>
      ),
      line: () => null,
      text: (g) => g.first.item_number,
      out: (g) => g.first.item_number,
      outLine: (g) => g.first.item_number,
      printLine: () => "",
      foot: () => "Total",
    },
    {
      key: "item_name",
      label: "Item Name",
      fixed: true,
      cell: (g) => g.first.item_name,
      line: () => <span className="muted stock-summary-under">└</span>,
      text: (g) => g.first.item_name,
      out: (g) => g.first.item_name,
      outLine: (g) => g.first.item_name,
      printLine: (_g, r) => (r.batch ? `Batch ${r.batch}` : "No batch"),
      foot: () => "",
    },
    {
      key: "item_group",
      label: "Item Group",
      standard: true,
      cell: (g) => g.first.item_group,
      line: () => null,
      text: (g) => g.first.item_group,
      out: (g) => g.first.item_group,
      outLine: (g) => g.first.item_group,
      foot: () => "",
    },
    {
      key: "brand",
      label: "Brand",
      standard: true,
      cell: (g) => g.first.brand,
      line: () => null,
      text: (g) => g.first.brand,
      out: (g) => g.first.brand,
      outLine: (g) => g.first.brand,
      foot: () => "",
    },
    {
      key: "origin",
      label: "Origin",
      standard: true,
      cell: (g) => g.first.origin ?? "",
      line: () => null,
      text: (g) => g.first.origin ?? "",
      out: (g) => g.first.origin ?? "",
      outLine: (g) => g.first.origin ?? "",
      foot: () => "",
    },
    lineColumn("batch", "Batch", (g) => many(new Set(g.lines.map((r) => r.batch)).size, "batch", "batches"), (r) => <BatchLink id={r.batch_id} number={r.batch} />),
    lineColumn(
      "warehouse",
      "Warehouse",
      (g) => {
        const stores = new Set(g.lines.map((r) => r.warehouse));
        return stores.size === 1 ? [...stores][0] : many(stores.size, "warehouse", "warehouses");
      },
      (r) => r.warehouse,
    ),
    lineColumn("bin", "Bin", (g) => many(g.lines.length, "bin", "bins"), (r) => r.bin),
    {
      key: "unit",
      label: "Unit",
      standard: true,
      cell: (g) => g.first.unit,
      line: (_g, r) => r.unit,
      text: (g) => g.first.unit,
      out: (g) => g.first.unit,
      outLine: (g) => g.first.unit,
      printLine: () => "",
      foot: (t) => t.unit,
    },
    {
      key: "qty",
      label: "Quantity",
      standard: true,
      num: true,
      cell: (g) => {
        const one = single(g);
        if (one) return ledgerLink(lineLedger(g, one), qty(g.qty), LINE_TITLE);
        return openLink(g, qty(g.qty), isOpen(g) ? "Hide its batches and bins" : "Show its batches and bins");
      },
      line: (g, r) => ledgerLink(lineLedger(g, r), qty(r.qty), LINE_TITLE),
      text: (g) => qty(g.qty),
      out: (g) => qty(g.qty),
      outLine: (_g, r) => qty(r.qty),
      foot: (t) => t.qty,
    },
    // "Held" and "Free" after Quantity when the As On date is today (Sidharth, 2026-12-14, preview 13).
    ...(live
      ? ([
          {
            key: "held",
            label: "Held",
            standard: true,
            num: true,
            cell: (g) => <span className="stock-held">{heldQty(g.held)}</span>,
            line: (_g, r) => <span className="stock-held">{heldQty(r.held)}</span>,
            text: (g) => heldQty(g.held),
            out: (g) => heldQty(g.held),
            outLine: (_g, r) => heldQty(r.held),
            foot: (t) => t.held,
          },
          {
            key: "free",
            label: "Free",
            standard: true,
            num: true,
            cell: (g) => <span className="stock-free">{qty(g.free)}</span>,
            line: (_g, r) => <span className="stock-free">{qty(r.free)}</span>,
            text: (g) => qty(g.free),
            out: (g) => qty(g.free),
            outLine: (_g, r) => qty(r.free),
            foot: (t) => t.free,
          },
        ] as SummaryColumn[])
      : []),
    {
      key: "rate",
      label: "Rate ₹",
      standard: true,
      num: true,
      cell: (g) => money(g.rate),
      line: (_g, r) => money(r.rate),
      text: (g) => money(g.rate),
      out: (g) => money(g.rate),
      outLine: (_g, r) => money(r.rate),
      foot: () => "",
    },
    {
      key: "value",
      label: "Value ₹",
      standard: true,
      num: true,
      cell: (g) => {
        const inCompany = itemCompany(g);
        if (inCompany !== null) return ledgerLink(ledgerHref(g.item, undefined, inCompany), rupees(g.value), "Open the Stock Ledger of this item, all batches and bins, up to the As On date");
        return openLink(g, rupees(g.value), "In more than one company: show its batches and bins");
      },
      line: (g, r) => ledgerLink(lineLedger(g, r), rupees(r.value), LINE_TITLE),
      text: (g) => rupees(g.value),
      out: (g) => rupees(g.value),
      outLine: (_g, r) => rupees(r.value),
      foot: (t) => t.value,
    },
  ];
  const columns = useColumns<ItemGroup>("stock-summary", all, { sort: false });
  const shown = columns.shown as SummaryColumn[];
  // Each shown column's search text: the screen's column searches, past the ▸ column.
  const typedOf = (key: string) => search[shown.findIndex((c) => c.key === key) + 1]?.trim() ?? "";
  const lineCols = shown.filter((c) => LINE_KEYS.includes(c.key));
  const itemCols = shown.filter((c) => !LINE_KEYS.includes(c.key));
  const lineSearch = lineCols.some((c) => typedOf(c.key));
  const typed = shown.some((c) => typedOf(c.key));
  const groups = useMemo(() => {
    const by = new Map<number, SummaryLine[]>();
    for (const r of data?.lines ?? []) by.set(r.item, [...(by.get(r.item) ?? []), r]);
    return [...by.entries()].map(([id, lines]) => group(id, lines));
  }, [data]);
  // A batch, warehouse or bin search keeps the items that have a matching line, with only those
  // lines (and their totals); the other searches look at the item's line.
  const found = groups
    .map((g) => {
      if (!lineSearch) return g;
      const lines = g.lines.filter((r) => lineCols.every((c) => !typedOf(c.key) || matches(c.lineText!(r), typedOf(c.key))));
      return lines.length ? group(g.item, lines) : null;
    })
    .filter((g): g is ItemGroup => !!g && (!live || !heldOnly || Number(g.held) > 0) && itemCols.every((c) => !typedOf(c.key) || matches(c.text?.(g) ?? "", typedOf(c.key))));
  const totals = (list: ItemGroup[]): Totals => {
    const units = new Set(list.map((g) => g.first.unit));
    const unit = units.size === 1 ? [...units][0] : "";
    return {
      unit,
      qty: unit ? qty(String(list.reduce((t, g) => t + Number(g.qty), 0))) : "",
      held: unit ? heldQty(String(list.reduce((t, g) => t + Number(g.held), 0))) : "",
      free: unit ? qty(String(list.reduce((t, g) => t + Number(g.free), 0))) : "",
      value: rupees(String(list.reduce((t, g) => t + Number(g.value), 0))),
    };
  };
  const total = totals(found);

  // Print and PDF follow the tick: each item's line, or with its batch and bin lines under it in
  // bold; Excel keeps every chosen column and groups the batch lines under their item so Excel's
  // 1 | 2 buttons fold them (Sidharth, 2026-12-14, previews 8 and 9 in mockups/stock-summary).
  // Each is "All" or "Filtered" (the column searches) as before (2026-12-04). All of them show the
  // person's chosen columns in their order (2026-12-22).
  const sheetOf = (list: ItemGroup[], excel: boolean): PrintSheet["sheets"] => {
    const t = totals(list);
    const sheet = (cols: SummaryColumn[], rows: string[][], extra: { bold?: number[]; outline?: number[] } = {}) => ({
      title: "Stock Summary",
      columns: cols.map((c) => (!excel && withLines && c.key === "item_name" ? "Item Name / Batch" : c.label)),
      rows: [...rows, cols.map((c) => c.foot(t))],
      right: cols.map((c) => !!c.num),
      text: cols.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0),
      ...extra,
    });
    if (!withLines) {
      const cols = itemCols;
      return [sheet(cols, list.map((g) => cols.map((c) => c.out(g))))];
    }
    const rows: string[][] = [];
    const bold: number[] = [];
    const outline: number[] = [];
    if (excel) {
      for (const g of list) {
        bold.push(rows.length);
        rows.push(shown.map((c) => c.out(g)));
        for (const r of g.lines) {
          outline.push(rows.length);
          rows.push(shown.map((c) => c.outLine(g, r)));
        }
      }
      return [sheet(shown, rows, { bold, outline })];
    }
    // The print puts the batch under the item's name and the group and brand beside it.
    const cols = shown.filter((c) => c.key !== "batch" && c.key !== "item_group" && c.key !== "brand");
    const under = (g: ItemGroup) =>
      shown
        .filter((c) => c.key === "item_group" || c.key === "brand")
        .map((c) => c.out(g))
        .filter(Boolean)
        .join(" · ");
    for (const g of list) {
      bold.push(rows.length);
      rows.push(cols.map((c) => (c.key === "item_name" && under(g) ? `${g.first.item_name}\n${under(g)}` : LINE_KEYS.includes(c.key) ? "" : c.out(g))));
      for (const r of g.lines) {
        rows.push(cols.map((c) => (c.printLine ?? c.outLine)(g, r)));
        if (live && r.held_for.length) rows.push(cols.map((c) => (c.key === "item_name" ? heldText(r.held_for) : "")));
      }
    }
    return [sheet(cols, rows, { bold })];
  };
  const scope = [
    data?.company_name,
    `As on ${dmy(asOn)}`,
    origin && `Origin ${nameOf(origins, origin)}`,
    certification && nameOf(certifications, certification),
    withLines ? "Batches and Bins" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const searched = shown
    .map((c) => (typedOf(c.key) ? `${c.label} "${typedOf(c.key)}"` : ""))
    .filter(Boolean)
    .join(", ");
  const filteredScope = `${scope} · Filtered: ${searched}`;
  const printAll = usePrintMenu({ title: "Stock Summary", scope, load: async () => sheetOf(groups, false) });
  const printFiltered = usePrintMenu({ title: "Stock Summary", scope: filteredScope, load: async () => sheetOf(found, false) });
  const [excelError, setExcelError] = useState("");
  const excel = (list: ItemGroup[], scopeText: string, stem: string) => () => {
    setExcelError("");
    download("v1/print/xlsx/", { title: "Stock Summary", scope: scopeText, sheets: sheetOf(list, true) }, `${stem}-${today()}.xlsx`).catch((e) =>
      setExcelError((e as Error).message),
    );
  };
  const count = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "item" : "items"}`;
  const filtered = (it: MenuItem): MenuItem =>
    !typed
      ? { ...it, disabled: true, detail: "type a search first", title: "Type in a column search first" }
      : found.length === 0
        ? { ...it, disabled: true, detail: count(0), title: "Nothing matches the column searches" }
        : { ...it, detail: count(found.length) };
  // "Schedule Email…": every item (column searches are not kept), with a moving "as on" date
  // (Sidharth, 2026-12-06), with or without the batch lines as the tick says.
  const scheduleParams = useMemo(
    (): Record<string, string> => ({
      ...(item ? { item } : {}),
      ...(allCompanies ? { companies: "all" } : {}),
      ...(origin ? { origin } : {}),
      ...(certification ? { certification } : {}),
      lines: withLines ? "batches" : "items",
    }),
    [item, withLines, allCompanies, origin, certification],
  );
  const schedule = useScheduleEmail({
    report: "stock-summary",
    title: "Stock Summary",
    company: companyId,
    params: scheduleParams,
    settings: [
      allCompanies ? "All Companies" : "",
      item ? "One item only" : "All items",
      origin && `Origin ${nameOf(origins, origin)}`,
      certification && nameOf(certifications, certification),
      withLines ? "with batches and bins" : "one line per item",
    ]
      .filter(Boolean)
      .join(", "),
  });
  const menuItems: MenuItem[] = [
    { label: "Print All", onClick: printAll.items[0].onClick, detail: count(groups.length) },
    filtered({ label: "Print Filtered", onClick: printFiltered.items[0].onClick }),
    { label: "Download PDF All", onClick: printAll.items[1].onClick, detail: count(groups.length) },
    filtered({ label: "Download PDF Filtered", onClick: printFiltered.items[1].onClick }),
    { label: "Export All", onClick: excel(groups, scope, "stock-summary"), detail: count(groups.length) },
    filtered({ label: "Export Filtered", onClick: excel(found, filteredScope, "stock-summary-filtered") }),
  ];
  const heldAt = shown.findIndex((c) => c.key === "held");

  return (
    <section className="page">
      <PageHeader
        title="Stock Summary"
        sub={`${data?.company_name ?? ""}: what is in stock on a day, one line per item; open an item for its batches and bins.${
          data ? ` ${count(groups.length)}${typed ? ` · ${found.length.toLocaleString("en-IN")} match your searches` : ""}` : ""
        }`}
        actions={
          <>
            {printAll.menu([...menuItems, schedule.item, columns.item])}
            {schedule.panel}
          </>
        }
      />
      {columns.panel}
      {printAll.panel}
      {printFiltered.panel}
      <ErrorNote error={excelError} />
      <Section title="Show">
        <div className="row report-filters">
          {companies.length > 1 && (
            <label>
              Company
              <Combobox options={companyChoices} value={allCompanies ? "all" : String(companyId)} onChange={pickCompany} ariaLabel="Company" />
            </label>
          )}
          <label>
            Origin
            <Combobox
              ariaLabel="Origin"
              empty="All Origins"
              value={origin}
              options={origins.filter((o) => o.is_active || String(o.id) === origin).map((o) => ({ value: String(o.id), label: o.name }))}
              onChange={setOrigin}
            />
          </label>
          <label>
            Certification
            <Combobox
              ariaLabel="Certification"
              empty="All Certifications"
              value={certification}
              options={certifications.filter((c) => c.is_active || String(c.id) === certification).map((c) => ({ value: String(c.id), label: c.name }))}
              onChange={setCertification}
            />
          </label>
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => setAsOn(e.target.value || today())} />
          </label>
          {live && (
            <label className="check">
              <input type="checkbox" checked={heldOnly} onChange={(e) => setHeldOnly(e.target.checked)} /> Only Items With Stock Held
            </label>
          )}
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
        <table className="report stock-summary" data-title="Stock Summary">
          <thead>
            {/* A new set of columns gets its own search boxes (ColumnSearch reads the headings once). */}
            <ColumnSearch key={shown.map((c) => c.key).join("|")} onSearch={setSearch} />
            <tr>
              <th className="no-print fold-all-cell" data-no-search="">
                <FoldAll
                  onExpand={() => {
                    setWithLines(true);
                    setOpened({});
                  }}
                  onCollapse={() => {
                    setWithLines(false);
                    setOpened({});
                  }}
                />
              </th>
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {found.length === 0 && (
              <tr>
                <td colSpan={shown.length + 1} className="small">
                  {typed ? "Nothing matches the column searches." : `Nothing in stock on ${dmy(data.as_on)}.`}
                </td>
              </tr>
            )}
            {found.map((g) => {
              const open = !single(g) && isOpen(g);
              return (
                <Fragment key={g.item}>
                  <tr className={`stock-summary-item${open ? " open" : ""}`}>
                    <td className="no-print">
                      {!single(g) && (
                        <button type="button" className="fold" aria-label={open ? "Hide its batches and bins" : "Show its batches and bins"} aria-expanded={open} onClick={() => toggle(g)}>
                          {open ? "▾" : "▸"}
                        </button>
                      )}
                    </td>
                    {shown.map((c) => (
                      <td key={c.key} className={c.num ? "num" : undefined}>
                        {c.cell(g)}
                      </td>
                    ))}
                  </tr>
                  {open &&
                    g.lines.map((r) => (
                      <Fragment key={`${r.batch_id}-${r.location_id}`}>
                        <tr className="stock-summary-line">
                          <td className="no-print" />
                          {shown.map((c) => (
                            <td key={c.key} className={c.num ? "num" : undefined}>
                              {c.line(g, r)}
                            </td>
                          ))}
                        </tr>
                        {live && r.held_for.length > 0 && (
                          <tr className="stock-held-for">
                            <td className="no-print" />
                            <td colSpan={heldAt >= 0 ? heldAt : shown.length} className="stock-held-who">
                              Held for{" "}
                              {r.held_for.map((h, n) => (
                                <span key={`${h.page}-${h.id}`}>
                                  {n > 0 && " · "}
                                  <a href={`#/companies/${r.company_id ?? companyId}/${h.page}?view=${h.id}`} onClick={go(`#/companies/${r.company_id ?? companyId}/${h.page}?view=${h.id}`)}>
                                    {h.label}
                                  </a>
                                  {h.bags ? ` · ${h.bags} ${h.bags === 1 ? "bag" : "bags"}` : ""} {qty(h.qty)}
                                </span>
                              ))}
                            </td>
                            {heldAt >= 0 && (
                              <>
                                <td className="num">{qty(r.held)}</td>
                                {shown.length - heldAt - 1 > 0 && <td colSpan={shown.length - heldAt - 1} />}
                              </>
                            )}
                          </tr>
                        )}
                      </Fragment>
                    ))}
                </Fragment>
              );
            })}
            {found.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {c.foot(total)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      )}
      {data && data.lines.length > 0 && (
        <p className="small no-print">
          Click ▸ or an item's quantity to see its batches and bins under it, or "Expand All" to open every item ("Collapse All" folds them again; Print, PDF and Excel show the batches and bins after "Expand All"). An item in one batch and bin shows them on its own line. Click an item number to open the item, a batch to trace it, an item's value for its Stock Ledger, and a quantity or value on a batch line for the Stock Ledger of that batch and bin. The totals add up the lines shown; the quantity total shows when they are all in one unit. "Actions ▾" › "Choose Columns…" picks which columns show and in what order.
        </p>
      )}
    </section>
  );
}

/** The Stock Ledger's columns; each line fills them by key. */
const LEDGER_COLUMNS: Column<never>[] = [
  { key: "date", label: "Date", fixed: true, cell: () => null },
  { key: "entry", label: "Entry", fixed: true, cell: () => null },
  { key: "batch", label: "Batch", standard: true, cell: () => null },
  { key: "bin", label: "Bin", standard: true, cell: () => null },
  { key: "in", label: "In", standard: true, num: true, cell: () => null },
  { key: "out", label: "Out", standard: true, num: true, cell: () => null },
  { key: "balance", label: "Balance", standard: true, num: true, cell: () => null },
  { key: "value", label: "Value ₹", standard: true, num: true, cell: () => null },
];

/** One line of a statement, its cells by column key, in the person's columns. */
export function Line(props: { shown: Column<never>[]; cells: Partial<Record<string, ReactNode>>; className?: string }) {
  return (
    <tr className={props.className}>
      {props.shown.map((c) => (
        <td key={c.key} className={c.num ? "num" : undefined}>
          {props.cells[c.key] ?? null}
        </td>
      ))}
    </tr>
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
  const [showHeld, setShowHeld] = useKept("Reports.StockLedger.held", false);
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
    if (showHeld) params.set("held", "1");
    setError("");
    api<StockLedger>(`v1/companies/${companyId}/stock-ledger/?${params}`).then(setData, setError);
  }, [companyId, item, from, to, branch, batch, place, showHeld]);
  const live = to === today();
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
  // "Choose Columns…" (Sidharth, 2026-12-22): each person picks and orders the columns; the
  // Opening, Closing and Held Today lines follow them, and so does Print (it reads the table).
  const columns = useColumns<never>("stock-ledger", LEDGER_COLUMNS, { sort: false });
  const shown = columns.shown;

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={data ? `${data.item_number} · stock in ${data.unit}: every move in and out, with the balance after each.` : "Pick an item to see every move in and out."}
        actions={printing.menu([...printing.items, columns.item])}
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
          <label className="check" title={live ? "" : "Held stock shows only up to today"}>
            <input type="checkbox" checked={showHeld && live} disabled={!live} onChange={(e) => setShowHeld(e.target.checked)} /> Show Held Stock
            {!live && <span className="small"> (only up to today)</span>}
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {columns.panel}
      {data && (
        <table className="report" data-title={title}>
          <thead>
            <tr>
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <Line shown={shown} cells={{ date: dmy(data.from), entry: <i>Opening</i>, balance: qty(data.opening_qty), value: rupees(data.opening_value) }} />
            {data.rows.map((r, n) => (
              <Line
                shown={shown}
                key={n}
                className={r.cancel ? "inactive" : ""}
                cells={{
                  date: dmy(r.date),
                  entry: (
                    <>
                      <EntryLink companyId={companyId} entry={r.entry} />
                      <span className="small">
                        {" "}
                        {r.entry.type_label}
                        {r.cancel ? " (cancelled)" : r.revaluation ? " (rate change)" : ""}
                      </span>
                    </>
                  ),
                  batch: <BatchLink id={r.batch_id} number={r.batch} />,
                  bin: r.place,
                  in: qty(r.qty_in),
                  out: qty(r.qty_out),
                  balance: qty(r.balance_qty),
                  value: rupees(r.balance_value),
                }}
              />
            ))}
            <Line shown={shown} className="report-total" cells={{ date: dmy(data.to), entry: "Closing", balance: qty(data.closing_qty), value: rupees(data.closing_value) }} />
            {data.held && (
              <>
                <tr className="ledger-held-head">
                  <td colSpan={shown.length}>
                    Held Today <span className="small">· kept aside, not yet delivered or issued</span>
                  </td>
                </tr>
                {data.held.length === 0 && (
                  <tr className="ledger-held">
                    <td />
                    {shown.length > 1 && <td colSpan={shown.length - 1}>Nothing held.</td>}
                  </tr>
                )}
                {data.held.map((h, n) => (
                  <Line
                shown={shown}
                    key={`h${n}`}
                    className="ledger-held"
                    cells={{
                      date: dmy(h.date),
                      entry: (
                        <>
                          <EntryLink companyId={companyId} entry={h.entry} />
                          <span className="small">
                            {" "}
                            {h.entry.type_label}
                            {h.for_entry && (
                              <>
                                {" for "}
                                <EntryLink companyId={companyId} entry={h.for_entry} />
                              </>
                            )}
                            {h.party && ` · ${h.party}`}
                          </span>{" "}
                          <span className={`held-status ${h.status === "Open" || h.status === "Draft" ? "" : "taken"}`}>{h.status}</span>
                        </>
                      ),
                      batch: <BatchLink id={h.batch_id} number={h.batch} />,
                      bin: (
                        <>
                          {h.place}
                          {h.bags > 0 && ` · ${h.bags} ${h.bags === 1 ? "bag" : "bags"}`}
                        </>
                      ),
                      out: <span className="stock-held">{qty(h.qty)}</span>,
                      balance: qty(h.balance_qty),
                    }}
                  />
                ))}
                <Line shown={shown} className="ledger-free" cells={{ date: dmy(data.to), entry: "Free to Use", out: qty(data.held_qty), balance: qty(data.free_qty) }} />
              </>
            )}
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

/** Opens the Stock Summary of one item, opened down to its batches and bins. */
export function openItemStock(companyId: number, itemId: number) {
  openTab(`#/companies/${companyId}/stock-summary?item=${itemId}`);
}

/** The "Inventory" box on an item's page (Sidharth, 2026-12-20, preview
 * mockups/item-inventory/1): the item's Stock Summary in the company picked at the top right,
 * on an As On date, one line per batch, warehouse and bin, with Held and Free for today. */
export function ItemInventory({ companyId, itemId, open = true }: { companyId: number; itemId: number; open?: boolean }) {
  // Always today's stock (Sidharth, 2026-12-21: no "As On" date, no summary tiles).
  const asOn = today();
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    setError("");
    api<Summary>(`v1/companies/${companyId}/stock-summary/?${new URLSearchParams({ as_on: asOn, item: String(itemId) })}`).then(setData, (e) => {
      setData(null);
      setError(e);
    });
  }, [companyId, itemId]);
  const lines = data?.lines ?? [];
  const live = !!data?.holds;
  const sum = (k: "qty" | "held" | "free" | "value") => lines.reduce((t, r) => t + Number(r[k]), 0);
  const total = { qty: sum("qty"), held: sum("held"), free: sum("free"), value: sum("value") };
  const rate = total.qty ? String(total.value / total.qty) : "";
  const unit = lines[0]?.unit ?? "";
  const batches = new Set(lines.map((r) => r.batch_id ?? 0)).size;
  const n = (v: number) => String(v);
  const heldQty = (v: string) => (Number(v) ? qty(v) : "");
  const ledgerHref = (r?: SummaryLine) => {
    const p = new URLSearchParams({ item: String(itemId), to: asOn });
    if (r) {
      p.set("branch", String(r.branch_id));
      p.set("location", String(r.location_id));
      if (r.batch_id) p.set("batch", String(r.batch_id));
    }
    return `#/companies/${companyId}/stock-ledger?${p}`;
  };
  const go = (href: string) => (e: React.MouseEvent) => {
    e.preventDefault();
    openTab(href);
  };
  const holders = lines.flatMap((r) => r.held_for);
  const summary = !data
    ? ""
    : lines.length === 0
      ? "Nothing in stock today"
      : [`${qty(n(total.qty))} ${unit} in stock`, live && total.held ? `${qty(n(total.held))} Held` : "", `₹${rupees(total.value.toFixed(2))}`].filter(Boolean).join(" · ");
  return (
    <Fold open={open} title="Inventory" summary={summary}>
      <ErrorNote error={error} />
      {data && lines.length === 0 && <p className="small">Nothing in stock today in {data.company_name}.</p>}
      {lines.length > 0 && (
        <>
          <div className="table-scroll">
            <table className="report">
              <thead>
                <tr>
                  <th>Batch</th>
                  <th>Warehouse</th>
                  <th>Bin</th>
                  <th className="num">Quantity{unit ? ` (${unit})` : ""}</th>
                  {live && (
                    <>
                      <th className="num">Held</th>
                      <th className="num">Free</th>
                    </>
                  )}
                  <th className="num">Rate ₹</th>
                  <th className="num">Value ₹</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((r) => (
                  <tr key={`${r.batch_id}-${r.location_id}`}>
                    <td>
                      <BatchLink id={r.batch_id} number={r.batch} />
                    </td>
                    <td>{r.warehouse}</td>
                    <td>{r.bin}</td>
                    <td className="num">
                      <a href={ledgerHref(r)} title="Open the Stock Ledger of this batch and bin up to the As On date" onClick={go(ledgerHref(r))}>
                        {qty(r.qty)}
                      </a>
                    </td>
                    {live && (
                      <>
                        <td className="num stock-held">{heldQty(r.held)}</td>
                        <td className="num">{qty(r.free)}</td>
                      </>
                    )}
                    <td className="num">{r.rate ? rupees(r.rate) : ""}</td>
                    <td className="num">{rupees(r.value)}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td colSpan={3}>
                    Total · {batches} {batches === 1 ? "batch" : "batches"} · {lines.length} {lines.length === 1 ? "bin" : "bins"}
                  </td>
                  <td className="num">{qty(n(total.qty))}</td>
                  {live && (
                    <>
                      <td className="num stock-held">{heldQty(n(total.held))}</td>
                      <td className="num">{qty(n(total.free))}</td>
                    </>
                  )}
                  <td className="num">{rate ? rupees(Number(rate).toFixed(2)) : ""}</td>
                  <td className="num">{rupees(total.value.toFixed(2))}</td>
                </tr>
              </tbody>
            </table>
          </div>
          {live && holders.length > 0 && (
            <p className="small">
              Held for{" "}
              {holders.map((h, k) => (
                <span key={`${h.page}-${h.id}-${k}`}>
                  {k > 0 && " · "}
                  <a href={`#/companies/${companyId}/${h.page}?view=${h.id}`} onClick={go(`#/companies/${companyId}/${h.page}?view=${h.id}`)}>
                    {h.label}
                  </a>{" "}
                  {qty(h.qty)}
                </span>
              ))}
            </p>
          )}
        </>
      )}
      <div className="side-buttons">
        <button type="button" className="link" onClick={() => openItemStock(companyId, itemId)}>
          Open in Stock Summary
        </button>
        <button type="button" className="link" onClick={() => openTab(ledgerHref())}>
          Stock Ledger
        </button>
      </div>
    </Fold>
  );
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
