import { Fragment, useEffect, useState } from "react";
import { api } from "./api";
import { Chevron, PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem } from "./Exchange";
import { openTab, SidePanel, SideRows } from "./Master";
import { dmy, rupees } from "./Reports";
import { useKept } from "./Keep";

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
    `/api/v1/companies/${companyId}/balance-sheet/pdf/?${query({ in: scale, ...(download ? { download: "1" } : {}) })}`;
  const printItems: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
  ];

  const noteOf = (n: number) => data?.notes.find((x) => x.number === n);
  const isOpen = (key: string) => all || opened.has(key);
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
              <label className="report-tick">
                <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show Ledgers Under Each Line
              </label>
            </div>
          </Section>
          <ErrorNote error={error} />
          {data && (
            <table className="report fin-statement" data-title="Balance Sheet">
              <thead>
                <tr>
                  <th>Particulars</th>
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
