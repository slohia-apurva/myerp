import { Fragment, useEffect, useState } from "react";
import { api, API_ROOT } from "./api";
import { Chevron, PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem } from "./Exchange";
import { openTab, SidePanel, SideRows } from "./Master";
import { dmy, rupees } from "./Reports";
import { useKept } from "./Keep";
import { FoldAll } from "./FoldAll";

/** Reports › Accounting › Balance Sheet (Sidharth, approved 2026-12-12, previews
 * mockups/balance-sheet/1-4): the Schedule III form as on a date with the year
 * before beside it. A line's arrow (or its amount) opens the ledger groups and
 * ledgers behind it, its Note No. shows the note at the right; a ledger opens its
 * Ledger Statement. The print is the classic boxed form made on the server. */

type Amounts = { now: string; before: string | null };
type Line = Amounts & { kind: "line"; key: string; label: string; letter: string; level: number; note: number };
type Caption = { kind: "caption"; label: string; letter: string };
type Head = { title: string; lines: (Line | Caption)[] };
type Side = Amounts & { title: string; heads: Head[] };
type NoteRow = Amounts & { kind: "group" | "ledger" | "text"; id: number | null; name: string; depth: number };
type Note = Amounts & { number: number; line: string; title: string; rows: NoteRow[] };
type BalanceSheet = {
  company_name: string;
  as_on: string;
  compare: string | null;
  year_start: string;
  sides: Side[];
  notes: Note[];
  checks: {
    difference: string;
    difference_before: string | null;
    profit_this_year: string;
    profit_earlier: string;
    suspense: string;
    branch: string;
  };
};

const today = () => new Date().toISOString().slice(0, 10);

/** Amounts In: what the figures are divided by on the screen and in the print. */
export const SCALES = [
  { value: "rupees", label: "Rupees", by: 1, unit: "₹" },
  { value: "thousands", label: "Thousands", by: 1e3, unit: "₹ thousands" },
  { value: "lakhs", label: "Lakhs", by: 1e5, unit: "₹ lakhs" },
  { value: "crores", label: "Crores", by: 1e7, unit: "₹ crores" },
];

/** An amount as a balance sheet shows it: a minus in brackets, nil as "-". */
export function figure(v: string | null, scale: string) {
  if (v == null) return "";
  const by = SCALES.find((s) => s.value === scale)?.by ?? 1;
  const n = Number(v) / by;
  if (Math.abs(n) < 0.005) return "-";
  const shown = rupees(n < 0 ? (-n).toFixed(2) : n.toFixed(2));
  return n < 0 ? `(${shown})` : shown;
}

const COMPARE = [
  { value: "year", label: "Year Before" },
  { value: "none", label: "None" },
];

export function BalanceSheetPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("BalanceSheet.asOn", today());
  const [compare, setCompare] = useKept("BalanceSheet.compare", "year");
  const [scale, setScale] = useKept("BalanceSheet.scale", "rupees");
  const [all, setAll] = useKept("BalanceSheet.all", false);
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const [noteShown, setNoteShown] = useState<number | null>(null);
  const [data, setData] = useState<BalanceSheet | null>(null);
  const [error, setError] = useState<unknown>("");

  const query = (more: Record<string, string> = {}) => {
    const q = new URLSearchParams({ as_on: asOn, ...more });
    if (compare === "none") q.set("compare", "none");
    return q;
  };
  useEffect(() => {
    setError("");
    api<BalanceSheet>(`v1/companies/${companyId}/balance-sheet/?${query()}`).then(setData, setError);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyId, asOn, compare]);

  const pdfUrl = (download = false) =>
    `${API_ROOT}/v1/companies/${companyId}/balance-sheet/pdf/?${query({ in: scale, ...(download ? { download: "1" } : {}) })}`;
  const printItems: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
  ];

  const noteOf = (n: number) => data?.notes.find((x) => x.number === n);
  // "Expand All" opens every line, "Collapse All" folds every line; ▸ / ▾ then flips one line.
  const isOpen = (key: string) => all !== opened.has(key);
  const toggle = (key: string) =>
    setOpened((o) => {
      const next = new Set(o);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const openLedger = (id: number) =>
    openTab(
      `#/companies/${companyId}/ledger-statement?${new URLSearchParams({
        ledger: String(id),
        from: data?.year_start ?? "",
        to: asOn,
      })}`,
    );
  const f = (v: string | null) => figure(v, scale);
  const unit = SCALES.find((s) => s.value === scale)?.unit ?? "₹";
  const compared = data?.compare != null;
  const shownNote = noteShown != null ? noteOf(noteShown) : undefined;
  const checks = data?.checks;

  const ledgerName = (r: NoteRow) =>
    r.kind === "ledger" && r.id != null ? (
      <a
        href={`#/companies/${companyId}/ledger-statement?ledger=${r.id}`}
        title="Open the Ledger Statement"
        onClick={(e) => {
          e.preventDefault();
          openLedger(r.id!);
        }}
      >
        {r.name}
      </a>
    ) : (
      r.name
    );

  return (
    <section className="page">
      <PageHeader
        title="Balance Sheet"
        sub={`${data?.company_name ?? ""}: Schedule III form, as on a date, with the year before beside it.`}
        actions={<ActionsMenu items={printItems} />}
      />
      <div className="doc-page">
        <div className="side-main">
          <Section title="Show">
            <div className="row report-filters">
              <label>
                As On
                <input type="date" value={asOn} max="9999-12-31" onChange={(e) => setAsOn(e.target.value || today())} />
              </label>
              <label>
                Compare With
                <Combobox options={COMPARE} value={compare} onChange={(v) => setCompare(v || "year")} ariaLabel="Compare With" />
              </label>
              <label>
                Amounts In
                <Combobox options={SCALES} value={scale} onChange={(v) => setScale(v || "rupees")} ariaLabel="Amounts In" />
              </label>
            </div>
          </Section>
          <ErrorNote error={error} />
          {data && (
            <table className="report fin-statement" data-title="Balance Sheet">
              <thead>
                <tr>
                  <th>
                    <FoldAll
                      onExpand={() => {
                        setAll(true);
                        setOpened(new Set());
                      }}
                      onCollapse={() => {
                        setAll(false);
                        setOpened(new Set());
                      }}
                    />
                    Particulars
                  </th>
                  <th className="fin-note">Note No.</th>
                  <th className="num">As on {dmy(data.as_on)} {unit}</th>
                  {compared && (
                    <th className="num">
                      As on {dmy(data.compare)} {unit}
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {data.sides.map((side) => (
                  <Fragment key={side.title}>
                    <tr className="fin-side">
                      <td colSpan={compared ? 4 : 3}>{side.title}</td>
                    </tr>
                    {side.heads.map((head) => (
                      <Fragment key={head.title}>
                        <tr className="fin-head">
                          <td colSpan={compared ? 4 : 3}>{head.title}</td>
                        </tr>
                        {head.lines.map((line) =>
                          line.kind === "caption" ? (
                            <tr key={line.label} className="fin-caption">
                              <td colSpan={compared ? 4 : 3}>
                                ({line.letter}) {line.label}
                              </td>
                            </tr>
                          ) : (
                            <Fragment key={line.key}>
                              <tr className={isOpen(line.key) ? "fin-line fin-open" : "fin-line"}>
                                <td style={{ paddingLeft: line.level === 2 ? 34 : 10 }}>
                                  <button
                                    className="fold no-print"
                                    aria-expanded={isOpen(line.key)}
                                    aria-label={`${isOpen(line.key) ? "Hide" : "Show"} the ledgers in ${line.label}`}
                                    onClick={() => toggle(line.key)}
                                  >
                                    <Chevron open={isOpen(line.key)} />
                                  </button>{" "}
                                  ({line.letter}){" "}
                                  <button type="button" className="fin-label" onClick={() => toggle(line.key)}>
                                    {line.label}
                                  </button>
                                </td>
                                <td className="fin-note">
                                  <button type="button" className="fin-label fin-noteno" title="Show the note" onClick={() => setNoteShown(line.note)}>
                                    {line.note}
                                  </button>
                                </td>
                                <td className="num">
                                  <button type="button" className="fin-amount" title="Show the ledgers behind it" onClick={() => toggle(line.key)}>
                                    {f(line.now)}
                                  </button>
                                </td>
                                {compared && <td className="num">{f(line.before)}</td>}
                              </tr>
                              {isOpen(line.key) &&
                                noteOf(line.note)?.rows.map((r, n) => (
                                  <tr key={n} className={`fin-under${r.kind === "group" ? " fin-group" : ""}`}>
                                    <td style={{ paddingLeft: (line.level === 2 ? 64 : 40) + r.depth * 22 }}>{ledgerName(r)}</td>
                                    <td />
                                    <td className="num">{f(r.now)}</td>
                                    {compared && <td className="num">{f(r.before)}</td>}
                                  </tr>
                                ))}
                            </Fragment>
                          ),
                        )}
                      </Fragment>
                    ))}
                    <tr className="report-total fin-total">
                      <td>TOTAL</td>
                      <td />
                      <td className="num">{f(side.now)}</td>
                      {compared && <td className="num">{f(side.before)}</td>}
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          )}
          {data && (
            <p className="small no-print">
              Click a line's arrow to see the ledger groups and ledgers in it, its Note No. for the note, or any amount for the ledgers behind it. A ledger opens its Ledger Statement, and each entry there opens the voucher.
            </p>
          )}
        </div>
        {data && checks && (
          <div className="doc-side">
            <SidePanel title="Checks">
              {Number(checks.difference) === 0 ? (
                <p className="fin-ok">✓ Assets equal Capital and Liabilities</p>
              ) : (
                <p className="error">
                  Capital and Liabilities differ from Assets by {rupees(Math.abs(Number(checks.difference)).toFixed(2))}. The opening balances entered on the ledgers do not add up.
                </p>
              )}
              <SideRows
                rows={[
                  [`Profit This Year (${dmy(data.year_start)} to ${dmy(data.as_on)})`, figure(checks.profit_this_year, "rupees")],
                  ["Profit of Earlier Years Not Yet Closed", figure(checks.profit_earlier, "rupees")],
                ]}
              />
              {Number(checks.suspense) !== 0 && (
                <p className="warn small">
                  ⚠ Suspense A/c holds {figure(checks.suspense, "rupees")}. It shows as its own line under Current Liabilities until cleared.
                </p>
              )}
              {Number(checks.branch) !== 0 && (
                <p className="warn small">
                  ⚠ Branch / Divisions holds {figure(checks.branch, "rupees")}. Balances between branches should come to nil.
                </p>
              )}
            </SidePanel>
            {shownNote && (
              <SidePanel title={`Note ${shownNote.number}: ${shownNote.title}`}>
                <table className="report fin-note-table">
                  <thead>
                    <tr>
                      <th>Particulars</th>
                      <th className="num">{dmy(data.as_on)}</th>
                      {compared && <th className="num">{dmy(data.compare)}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {shownNote.rows.map((r, n) => (
                      <tr key={n} className={r.kind === "group" ? "fin-group" : ""}>
                        <td style={{ paddingLeft: 8 + r.depth * 14 }}>{ledgerName(r)}</td>
                        <td className="num">{r.kind === "group" ? "" : f(r.now)}</td>
                        {compared && <td className="num">{r.kind === "group" ? "" : f(r.before)}</td>}
                      </tr>
                    ))}
                    <tr className="report-total">
                      <td>Total</td>
                      <td className="num">{f(shownNote.now)}</td>
                      {compared && <td className="num">{f(shownNote.before)}</td>}
                    </tr>
                  </tbody>
                </table>
                <div className="popup-actions">
                  <button type="button" className="secondary" onClick={() => setNoteShown(null)}>
                    Close
                  </button>
                </div>
              </SidePanel>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

type PlLine = Amounts & { kind: "line"; key: string; label: string; letter: string; note: number };
type ProfitAndLoss = {
  company_name: string;
  from: string;
  to: string;
  compare_from: string | null;
  compare_to: string | null;
  income: PlLine[];
  total_income: Amounts;
  expenses: PlLine[];
  total_expenses: Amounts;
  firm: boolean;
  steps: { before_partners?: string; partners?: string; before_tax: string; tax: string; profit: string };
  before_partners: Amounts | null;
  partners: PlLine | null;
  before_tax: Amounts;
  taxes: PlLine[];
  profit: Amounts;
  notes: Note[];
  checks: {
    balance_sheet_profit: string | null;
    matches_balance_sheet: boolean;
    opening_stock: string;
    closing_stock: string;
    gross_profit: string;
    margin: string | null;
  };
};

/** Reports › Accounting › Profit and Loss Account (Sidharth, approved 2026-12-12,
 * previews mockups/profit-and-loss/1-3): the Statement of Profit and Loss in the
 * Schedule III form for a period, with the same period a year before beside it. Its
 * notes carry on from the Balance Sheet's. */
export function ProfitAndLossPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ProfitAndLoss.from", "");
  const [to, setTo] = useKept("ProfitAndLoss.to", today());
  const [compare, setCompare] = useKept("ProfitAndLoss.compare", "year");
  const [scale, setScale] = useKept("ProfitAndLoss.scale", "rupees");
  const [all, setAll] = useKept("ProfitAndLoss.all", false);
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const [noteShown, setNoteShown] = useState<number | null>(null);
  const [data, setData] = useState<ProfitAndLoss | null>(null);
  const [error, setError] = useState<unknown>("");

  const query = (more: Record<string, string> = {}) => {
    const q = new URLSearchParams({ to, ...more });
    if (from) q.set("from", from);
    if (compare === "none") q.set("compare", "none");
    return q;
  };
  useEffect(() => {
    setError("");
    api<ProfitAndLoss>(`v1/companies/${companyId}/profit-and-loss/?${query()}`).then((d) => {
      setData(d);
      if (!from) setFrom(d.from);
    }, setError);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyId, from, to, compare]);

  const pdfUrl = (download = false) =>
    `${API_ROOT}/v1/companies/${companyId}/profit-and-loss/pdf/?${query({ in: scale, ...(download ? { download: "1" } : {}) })}`;
  const printItems: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
  ];
  const noteOf = (n: number) => data?.notes.find((x) => x.number === n);
  // "Expand All" opens every line, "Collapse All" folds every line; ▸ / ▾ then flips one line.
  const isOpen = (key: string) => all !== opened.has(key);
  const toggle = (key: string) =>
    setOpened((o) => {
      const next = new Set(o);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const openLedger = (id: number) =>
    openTab(`#/companies/${companyId}/ledger-statement?${new URLSearchParams({ ledger: String(id), from: data?.from ?? "", to })}`);
  const f = (v: string | null) => figure(v, scale);
  const unit = SCALES.find((s) => s.value === scale)?.unit ?? "₹";
  const compared = data?.compare_to != null;
  const cols = compared ? 4 : 3;
  const shownNote = noteShown != null ? noteOf(noteShown) : undefined;
  const checks = data?.checks;
  const ledgerName = (r: NoteRow) =>
    r.kind === "ledger" && r.id != null ? (
      <a
        href={`#/companies/${companyId}/ledger-statement?ledger=${r.id}`}
        title="Open the Ledger Statement"
        onClick={(e) => {
          e.preventDefault();
          openLedger(r.id!);
        }}
      >
        {r.name}
      </a>
    ) : (
      r.name
    );

  const lineRows = (line: PlLine, label: string, indent: number) => (
    <Fragment key={line.key}>
      <tr className={isOpen(line.key) ? "fin-line fin-open" : "fin-line"}>
        <td style={{ paddingLeft: indent }}>
          <button
            className="fold no-print"
            aria-expanded={isOpen(line.key)}
            aria-label={`${isOpen(line.key) ? "Hide" : "Show"} the ledgers in ${line.label}`}
            onClick={() => toggle(line.key)}
          >
            <Chevron open={isOpen(line.key)} />
          </button>{" "}
          {label}{" "}
          <button type="button" className="fin-label" onClick={() => toggle(line.key)}>
            {line.label}
          </button>
        </td>
        <td className="fin-note">
          <button type="button" className="fin-label fin-noteno" title="Show the note" onClick={() => setNoteShown(line.note)}>
            {line.note}
          </button>
        </td>
        <td className="num">
          <button type="button" className="fin-amount" title="Show the ledgers behind it" onClick={() => toggle(line.key)}>
            {f(line.now)}
          </button>
        </td>
        {compared && <td className="num">{f(line.before)}</td>}
      </tr>
      {isOpen(line.key) &&
        noteOf(line.note)?.rows.map((r, n) => (
          <tr key={n} className={`fin-under${r.kind === "group" ? " fin-group" : ""}`}>
            <td style={{ paddingLeft: indent + 30 + r.depth * 22 }}>{ledgerName(r)}</td>
            <td />
            <td className="num">{f(r.now)}</td>
            {compared && <td className="num">{f(r.before)}</td>}
          </tr>
        ))}
    </Fragment>
  );
  const sumRow = (label: string, a: Amounts, big = false) => (
    <tr className={big ? "report-total fin-total fin-profit" : "report-total"}>
      <td>{label}</td>
      <td />
      <td className="num">{f(a.now)}</td>
      {compared && <td className="num">{f(a.before)}</td>}
    </tr>
  );
  const stepRow = (label: string, a: Amounts) => (
    <tr className="fin-head" key={label}>
      <td colSpan={2}>{label}</td>
      <td className="num">{f(a.now)}</td>
      {compared && <td className="num">{f(a.before)}</td>}
    </tr>
  );
  const period = (a: string | null, b: string | null) => `${dmy(a)} to ${dmy(b)}`;

  return (
    <section className="page">
      <PageHeader
        title="Profit and Loss Account"
        sub={`${data?.company_name ?? ""}: Schedule III form, for a period, with the same period a year before beside it.`}
        actions={<ActionsMenu items={printItems} />}
      />
      <div className="doc-page">
        <div className="side-main">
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
              <label>
                Compare With
                <Combobox options={PERIOD_COMPARE} value={compare} onChange={(v) => setCompare(v || "year")} ariaLabel="Compare With" />
              </label>
              <label>
                Amounts In
                <Combobox options={SCALES} value={scale} onChange={(v) => setScale(v || "rupees")} ariaLabel="Amounts In" />
              </label>
            </div>
          </Section>
          <ErrorNote error={error} />
          {data && (
            <table className="report fin-statement" data-title="Profit and Loss Account">
              <thead>
                <tr>
                  <th>
                    <FoldAll
                      onExpand={() => {
                        setAll(true);
                        setOpened(new Set());
                      }}
                      onCollapse={() => {
                        setAll(false);
                        setOpened(new Set());
                      }}
                    />
                    Particulars
                  </th>
                  <th className="fin-note">Note No.</th>
                  <th className="num">
                    {period(data.from, data.to)} {unit}
                  </th>
                  {compared && (
                    <th className="num">
                      {period(data.compare_from, data.compare_to)} {unit}
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {data.income.map((r) => lineRows(r, `${r.letter}.`, 10))}
                {sumRow("III. Total Income (I + II)", data.total_income)}
                <tr className="fin-side">
                  <td colSpan={cols}>IV. EXPENSES</td>
                </tr>
                {data.expenses.map((r) => lineRows(r, `(${r.letter})`, 10))}
                {sumRow("Total Expenses (IV)", data.total_expenses)}
                {data.firm && data.before_partners && stepRow(data.steps.before_partners ?? "", data.before_partners)}
                {data.firm &&
                  (data.partners ? (
                    <Fragment key="partners">
                      <tr className="fin-side">
                        <td colSpan={cols}>{data.steps.partners?.toUpperCase()}</td>
                      </tr>
                      {lineRows(data.partners, "", 10)}
                    </Fragment>
                  ) : (
                    stepRow(data.steps.partners ?? "", { now: "0.00", before: compared ? "0.00" : null })
                  ))}
                {stepRow(data.steps.before_tax, data.before_tax)}
                {data.taxes.length > 0 && (
                  <>
                    <tr className="fin-side">
                      <td colSpan={cols}>{data.steps.tax.toUpperCase()}</td>
                    </tr>
                    {data.taxes.map((t) => lineRows(t, `(${t.letter})`, 10))}
                  </>
                )}
                {sumRow(data.steps.profit, data.profit, true)}
              </tbody>
            </table>
          )}
          {data && (
            <p className="small no-print">
              Click a line's arrow to see the ledger groups and ledgers in it, its Note No. for the note, or any amount for the ledgers behind it. A ledger opens its Ledger Statement for the same From and To, and each entry there opens the voucher.
            </p>
          )}
        </div>
        {data && checks && (
          <div className="doc-side">
            <SidePanel title="Checks">
              {checks.balance_sheet_profit != null &&
                (checks.matches_balance_sheet ? (
                  <p className="fin-ok">✓ Profit matches the Balance Sheet</p>
                ) : (
                  <p className="error">The Balance Sheet shows a different profit for this year. Please tell us: the books do not add up.</p>
                ))}
              <SideRows
                rows={[
                  ...(checks.balance_sheet_profit != null
                    ? ([[`On the Balance Sheet as on ${dmy(data.to)}`, figure(checks.balance_sheet_profit, "rupees")]] as [string, string][])
                    : []),
                  [`Opening Stock ${dmy(data.from)}`, figure(checks.opening_stock, "rupees")],
                  [`Closing Stock ${dmy(data.to)}`, figure(checks.closing_stock, "rupees")],
                  ["Gross Profit", figure(checks.gross_profit, "rupees")],
                  ["Net Profit Margin", checks.margin != null ? `${checks.margin} %` : ""],
                ]}
              />
            </SidePanel>
            {shownNote && (
              <SidePanel title={`Note ${shownNote.number}: ${shownNote.title}`}>
                <table className="report fin-note-table">
                  <thead>
                    <tr>
                      <th>Particulars</th>
                      <th className="num">{dmy(data.to)}</th>
                      {compared && <th className="num">{dmy(data.compare_to)}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {shownNote.rows.map((r, n) => (
                      <tr key={n} className={r.kind === "group" ? "fin-group" : ""}>
                        <td style={{ paddingLeft: 8 + r.depth * 14 }}>{ledgerName(r)}</td>
                        <td className="num">{r.kind === "group" ? "" : f(r.now)}</td>
                        {compared && <td className="num">{r.kind === "group" ? "" : f(r.before)}</td>}
                      </tr>
                    ))}
                    <tr className="report-total">
                      <td>Total</td>
                      <td className="num">{f(shownNote.now)}</td>
                      {compared && <td className="num">{f(shownNote.before)}</td>}
                    </tr>
                  </tbody>
                </table>
                <div className="popup-actions">
                  <button type="button" className="secondary" onClick={() => setNoteShown(null)}>
                    Close
                  </button>
                </div>
              </SidePanel>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

const PERIOD_COMPARE = [
  { value: "year", label: "Same Period Year Before" },
  { value: "none", label: "None" },
];
