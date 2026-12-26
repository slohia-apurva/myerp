import { useEffect, useMemo, useState } from "react";
import { FoldAll } from "./FoldAll";
import { api, API_ROOT } from "./api";
import { Chevron, LevelPicker, PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, usePrintMenu } from "./Exchange";
import { openTab } from "./Master";
import { dmy, EntryLink, Line, rupees } from "./Reports";
import { useColumns, type Column } from "./Columns";
import { useItemSearch } from "./ItemSearch";
import { useKept } from "./Keep";

/** Accounts reports, read straight from the general ledger (Sidharth, 2026-11-18,
 * preview mockups/reports/1-reports-preview.png): the Trial Balance under the
 * ledger groups, and the Ledger Statement of one ledger. */

type TbRow = {
  kind: "group" | "ledger";
  id: number;
  name: string;
  depth: number;
  parent: number | null;
  opening: string;
  debit: string;
  credit: string;
  closing: string;
};
type TrialBalance = {
  company_name: string;
  from: string;
  to: string;
  rows: TbRow[];
  total: { opening: string; debit: string; credit: string; closing: string };
};
type Entry = { type: string; type_label: string; id: number; number: string; page: string };
type StatementRow = {
  date: string;
  entry: Entry;
  cancel: boolean;
  particulars: string;
  remarks: string;
  debit: string;
  credit: string;
  balance: string;
};
type Statement = {
  company_name: string;
  ledger: number;
  ledger_name: string;
  group_name: string;
  from: string;
  to: string;
  opening: string;
  rows: StatementRow[];
  total_debit: string;
  total_credit: string;
  closing: string;
};

const today = () => new Date().toISOString().slice(0, 10);

/** A signed balance (debit positive) as "1,000.00 Dr" or "1,000.00 Cr"; nothing for zero. */
export function drCr(v: string) {
  const n = Number(v || 0);
  if (n === 0) return "";
  return `${rupees(String(Math.abs(n)))} ${n > 0 ? "Dr" : "Cr"}`;
}
const amount = (v: string) => (Number(v || 0) === 0 ? "" : rupees(v));

function hashParam(key: string): string {
  const query = window.location.hash.split("?")[1] ?? "";
  return new URLSearchParams(query).get(key) ?? "";
}

/** Reports › Trial Balance: every ledger's opening, debits, credits and closing in a period. */
export function TrialBalancePage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("Books.74.from", "");
  const [to, setTo] = useKept("Books.75.to", today());
  const [data, setData] = useState<TrialBalance | null>(null);
  const [error, setError] = useState<unknown>("");
  const [folded, setFolded] = useState<Set<number>>(new Set());
  const [level, setLevel] = useState<number | null>(Infinity);
  useEffect(() => {
    const params = new URLSearchParams({ to });
    if (from) params.set("from", from);
    setError("");
    api<TrialBalance>(`v1/companies/${companyId}/trial-balance/?${params}`).then((d) => {
      setData(d);
      if (!from) setFrom(d.from);
    }, setError);
  }, [companyId, from, to]);
  const printing = usePrintMenu({
    title: "Trial Balance",
    scope: [data?.company_name, data && `${dmy(data.from)} to ${dmy(data.to)}`].filter(Boolean).join(" · "),
  });
  const groups = useMemo(() => (data?.rows ?? []).filter((r) => r.kind === "group"), [data]);
  const deepest = Math.max(0, ...groups.map((g) => g.depth));
  const showLevels = (n: number) => {
    setLevel(n);
    setFolded(new Set(groups.filter((g) => g.depth >= n - 1).map((g) => g.id)));
  };
  const toggle = (id: number) =>
    setFolded((f) => {
      setLevel(null);
      const next = new Set(f);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  // A row shows when no group above it is folded.
  const visible = useMemo(() => {
    const parentOf = new Map(groups.map((g) => [g.id, g.parent]));
    const hidden = (r: TbRow) => {
      for (let p = r.parent; p != null; p = parentOf.get(p) ?? null) if (folded.has(p)) return true;
      return false;
    };
    return (data?.rows ?? []).filter((r) => !hidden(r));
  }, [data, groups, folded]);
  const openLedger = (id: number) =>
    openTab(`#/companies/${companyId}/ledger-statement?${new URLSearchParams({ ledger: String(id), from, to })}`);
  const diff = data ? Number(data.total.debit) - Number(data.total.credit) : 0;

  return (
    <section className="page">
      <PageHeader
        title="Trial Balance"
        sub={`${data?.company_name ?? ""}: each ledger's opening, debits, credits and closing, under its groups.`}
        actions={printing.buttons}
      />
      {printing.panel}
      <Section title="Show">
        <div className="row report-filters">
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => setTo(e.target.value || today())} />
          </label>
        </div>
        <LevelPicker levels={deepest + 1} value={level} onPick={showLevels} />
        <FoldAll onExpand={() => showLevels(Infinity)} onCollapse={() => showLevels(1)} />
      </Section>
      <ErrorNote error={error} />
      {data && data.rows.length === 0 && <p className="small">No balances or entries in this period.</p>}
      {data && data.rows.length > 0 && (
        <table className="report" data-title="Trial Balance">
          <thead>
            <tr>
              <th>Ledger Group / Ledger</th>
              <th className="num">Opening ₹</th>
              <th className="num">Debit ₹</th>
              <th className="num">Credit ₹</th>
              <th className="num">Closing ₹</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((r) => (
              <tr key={`${r.kind}${r.id}`} className={r.kind === "group" ? "report-l1" : ""}>
                <td style={{ paddingLeft: 10 + r.depth * 22 }}>
                  {r.kind === "group" ? (
                    <>
                      <button
                        className="fold no-print"
                        aria-expanded={!folded.has(r.id)}
                        aria-label={`${folded.has(r.id) ? "Show" : "Hide"} what is under ${r.name}`}
                        onClick={() => toggle(r.id)}
                      >
                        <Chevron open={!folded.has(r.id)} />
                      </button>{" "}
                      {r.name}
                    </>
                  ) : (
                    <a
                      href={`#/companies/${companyId}/ledger-statement?ledger=${r.id}`}
                      title="Open the Ledger Statement"
                      onClick={(e) => {
                        e.preventDefault();
                        openLedger(r.id);
                      }}
                    >
                      {r.name}
                    </a>
                  )}
                </td>
                <td className="num">{drCr(r.opening)}</td>
                <td className="num">{amount(r.debit)}</td>
                <td className="num">{amount(r.credit)}</td>
                <td className="num">{drCr(r.closing)}</td>
              </tr>
            ))}
            <tr className="report-total">
              <td>Total</td>
              <td className="num">{drCr(data.total.opening)}</td>
              <td className="num">{rupees(data.total.debit)}</td>
              <td className="num">{rupees(data.total.credit)}</td>
              <td className="num">{drCr(data.total.closing)}</td>
            </tr>
          </tbody>
        </table>
      )}
      {data && data.rows.length > 0 && (
        <p className={`small no-print${diff ? " error" : ""}`}>
          {diff
            ? `Debits and credits differ by ${rupees(String(Math.abs(diff)))}. The opening balances entered on the ledgers do not add up.`
            : "Debits equal credits. Click a ledger to open its Ledger Statement."}
        </p>
      )}
    </section>
  );
}

type LedgerPick = { id: number; name: string; group_name?: string };

/** Reports › Ledger Statement: every entry to one ledger, with the balance after each. */
/** The Ledger Statement's columns; each line fills them by key. */
const STATEMENT_COLUMNS: Column<never>[] = [
  { key: "date", label: "Date", fixed: true, cell: () => null },
  { key: "entry", label: "Entry", fixed: true, cell: () => null },
  { key: "particulars", label: "Particulars", standard: true, cell: () => null },
  { key: "debit", label: "Debit ₹", standard: true, num: true, cell: () => null },
  { key: "credit", label: "Credit ₹", standard: true, num: true, cell: () => null },
  { key: "balance", label: "Balance ₹", standard: true, num: true, cell: () => null },
];

export function LedgerStatementPage({ companyId }: { companyId: number }) {
  const [ledger, setLedger] = useKept("Books.215.ledger", hashParam("ledger"));
  // The picker asks the server as the person types (first 50 matches and the picked one),
  // never the whole list of 10,000+ ledgers (2026-11-26).
  const { items: ledgers, onType } = useItemSearch<LedgerPick>(`v1/companies/${companyId}/ledgers/?lean=1`, [ledger]);
  const [from, setFrom] = useKept("Books.216.from", hashParam("from"));
  const [to, setTo] = useKept("Books.217.to", hashParam("to") || today());
  const [data, setData] = useState<Statement | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (!ledger) {
      setData(null);
      return;
    }
    const params = new URLSearchParams({ ledger, to });
    if (from) params.set("from", from);
    setError("");
    api<Statement>(`v1/companies/${companyId}/ledger-statement/?${params}`).then((d) => {
      setData(d);
      if (!from) setFrom(d.from);
    }, setError);
  }, [companyId, ledger, from, to]);
  const title = data ? `Ledger Statement: ${data.ledger_name}` : "Ledger Statement";
  // The print is made on the server in the coloured look of the other prints
  // (Sidharth, 2026-11-29, mockups/ledger-statement/4): heading, "Ledger" and
  // "Summary" boxes, then every entry with the balance after it.
  const pdfUrl = (download = false) => {
    const q = new URLSearchParams({ ledger, to });
    if (from) q.set("from", from);
    if (download) q.set("download", "1");
    return `${API_ROOT}/v1/companies/${companyId}/ledger-statement/pdf/?${q}`;
  };
  // "Choose Columns…" (Sidharth, 2026-12-22) picks and orders the columns on the screen; the
  // print keeps its approved layout.
  const columns = useColumns<never>("ledger-statement", STATEMENT_COLUMNS, { sort: false });
  const shown = columns.shown;
  const printItems: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
  ];

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={data ? `${data.group_name}: every entry, with the balance after each.` : "Pick a ledger to see every entry to it."}
        actions={<ActionsMenu items={[...printItems, columns.item]} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters">
          <label>
            Ledger
            <Combobox
              options={ledgers.map((l) => ({ value: String(l.id), label: l.name, hint: l.group_name }))}
              value={ledger}
              onChange={setLedger}
              onType={onType}
              placeholder="Type to search ledgers…"
              ariaLabel="Ledger"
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
        </div>
      </Section>
      <ErrorNote error={error} />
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
            <Line shown={shown} cells={{ date: dmy(data.from), entry: <i>Opening</i>, balance: drCr(data.opening) || "0.00" }} />
            {data.rows.map((r, n) => (
              <Line
                key={n}
                shown={shown}
                className={r.cancel ? "inactive" : ""}
                cells={{
                  date: dmy(r.date),
                  entry: (
                    <>
                      <EntryLink companyId={companyId} entry={r.entry} />
                      <span className="small">
                        {" "}
                        {r.entry.type_label}
                        {r.cancel ? " (cancelled)" : ""}
                      </span>
                    </>
                  ),
                  particulars: (
                    <>
                      {r.particulars}
                      {r.remarks && <div className="small">{r.remarks}</div>}
                    </>
                  ),
                  debit: amount(r.debit),
                  credit: amount(r.credit),
                  balance: drCr(r.balance) || "0.00",
                }}
              />
            ))}
            <Line
              shown={shown}
              className="report-total"
              cells={{ date: dmy(data.to), entry: "Closing", debit: rupees(data.total_debit), credit: rupees(data.total_credit), balance: drCr(data.closing) || "0.00" }}
            />
          </tbody>
        </table>
      )}
      {data && data.rows.length === 0 && <p className="small">No entries in this period.</p>}
    </section>
  );
}
