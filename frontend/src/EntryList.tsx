import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import { api } from "./api";
import { Cells, TotalRow, useColumns, type Column } from "./Columns";
import { readTables, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import type { Paged } from "./Pager";
import { useOnReturn } from "./Refresh";
import { money } from "./Companies";

/** One page of an entry list as the server sends it, with the amount columns added up over
 * every page. */
export type EntryPage<T> = Paged<T> & { totals: Record<string, string> };

/** The last page each list showed in this tab: coming back to a list shows it at once while the
 * fresh page is fetched, instead of an empty table first. */
const lastShown = new Map<string, unknown>();

/**
 * An entry list (orders, receipts, invoices…) read 25 rows at a time from the server
 * (Sidharth, 2026-11-30: "make sure these listing screens load faster"): the search box under
 * each column, the page and the sorted heading all go to the server, so the list stays quick
 * however many entries a company has. `url` is the list's address with its own filters (the
 * view picker); `name` keeps the page and searches when the person comes back.
 */
export function useEntryList<T>(props: {
  name: string;
  list: string;
  url: string;
  all: Column<T>[];
  start?: Record<string, string>;
  /** The screen shows something else for now (another view): nothing is fetched. */
  off?: boolean;
}) {
  const columns = useColumns(props.list, props.all);
  const [page, setPage] = useKept(`${props.name}.page`, 1);
  const [search, setSearchNow] = useKept<Record<string, string>>(`${props.name}.search`, () => props.start ?? {});
  // What is sent: the boxes as typed, a moment after the last key.
  const [sent, setSent] = useState(search);
  const [data, setData] = useState<EntryPage<T> | null>(() => (lastShown.get(props.url) as EntryPage<T> | undefined) ?? null);
  const [error, setError] = useState("");
  useEffect(() => {
    const t = window.setTimeout(() => setSent(search), 300);
    return () => window.clearTimeout(t);
  }, [search]);
  const setSearch = useCallback(
    (next: Record<string, string>) => {
      setSearchNow(next);
      setPage(1);
    },
    [setSearchNow, setPage],
  );
  const query = useCallback(
    (pageParam: string) => {
      const q = new URLSearchParams({ page: pageParam });
      for (const c of props.all) {
        const v = sent[c.key]?.trim();
        if (v) q.set(c.search ?? c.key, v);
      }
      if (columns.sort) q.set("sort", columns.sort);
      return `${props.url}${props.url.includes("?") ? "&" : "?"}${q}`;
    },
    [props.url, props.all, sent, columns.sort],
  );
  // Only the newest answer is shown, so a slow page never overwrites a later one.
  const asked = useRef(0);
  const reload = useCallback(() => {
    const n = ++asked.current;
    if (props.off) return Promise.resolve();
    return api<EntryPage<T>>(query(String(page))).then(
      (d) => {
        if (n !== asked.current) return;
        setData(d);
        lastShown.set(props.url, d);
        setError("");
        if (d.page !== page) setPage(d.page);
      },
      (err: Error) => n === asked.current && setError(err.message),
    );
  }, [query, page, setPage, props.off]);
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  /** For Print and Download PDF: every row found, not just this page, laid out as on screen. */
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const every = await api<EntryPage<T>>(query("all"));
    const box = document.createElement("div");
    const root = createRoot(box);
    flushSync(() =>
      root.render(
        <table>
          <thead>
            <tr>
              {columns.shown.map((c) => (
                <th key={c.key}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {every.results.map((r, i) => (
              <tr key={i}>
                <Cells shown={columns.shown} row={r} />
              </tr>
            ))}
          </tbody>
        </table>,
      ),
    );
    const sheets = readTables(box, "");
    root.unmount();
    const totals = columns.shown.map((c, i) => (c.total ? money(every.totals[c.key] ?? "0") : i === 0 ? "Total" : ""));
    if (sheets[0] && columns.shown.some((c) => c.total) && every.results.length > 1) sheets[0].rows.push(totals);
    return sheets;
  }, [query, columns.shown]);
  const rows = data?.results ?? [];
  const filtered = Object.values(search).some((v) => v.trim());
  return { columns, data, rows, page, setPage, search, setSearch, filtered, reload, error, load };
}

/** The Total line of a paged entry list: the server's sums over every page. */
export function PagedTotalRow<T>(props: { shown: Column<T>[]; data: EntryPage<T> | null; show: (n: number) => ReactNode }) {
  if (!props.data || props.data.count < 2) return null;
  const t = props.data.totals;
  const one = props.shown.map((c) => ({ ...c, total: c.total ? () => Number(t[c.key] ?? 0) : undefined }));
  // TotalRow adds each column up over the rows given: one row carrying the server's sums.
  return <TotalRow shown={one} rows={[null as unknown as T]} show={props.show} />;
}
