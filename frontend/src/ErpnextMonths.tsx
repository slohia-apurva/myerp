import { useCallback, useEffect, useRef, useState } from "react";
import { api, upload, type SignedIn } from "./api";
import { PageHeader, Section } from "./Brand";
import { money } from "./Companies";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { openTab } from "./Master";

/**
 * Admin › Migration Tools › Entries From ERPNext (preview mockups/erpnext-entries/1, approved by
 * Sidharth 2026-12-03): ERPNext's entries one month at a time, oldest first. The month file is
 * checked line by line, then imported step by step (the page asks for the next step until the
 * month is in, and carries on when it is opened again), and MyERP's month-end balances are
 * compared with ERPNext's. Only the latest month can be removed again. Owner only. Served by
 * core/erpnext_months.py.
 */

type Problem = { sheet: string; row: number | string; number: string; problem: string };
type TbCheck = { difference: string; lines: [string, string, string, string][] };
type StockCheck = {
  value_difference: string;
  qty_differences: number;
  lines: [string, string, string, string, string, string, string][];
};
type Month = {
  id: number;
  month: string;
  label: string;
  status: "importing" | "stopped" | "imported" | "removing" | "removed";
  status_label: string;
  file_name: string;
  total: number;
  done: number;
  posted: number;
  error: string;
  check: { tb?: TbCheck | null; stock?: StockCheck | null };
  created_by: string;
  created_at: string;
  finished_at: string | null;
};
type Months = {
  company: number;
  company_name: string;
  next_month: string | null;
  next_label: string;
  busy: number | null;
  latest: number | null;
  months: Month[];
  maps: { warehouses: number; accounts: number };
};
type Checked = {
  month: string | null;
  entries: number;
  types: [string, number, string][];
  has_tb: boolean;
  has_balance: boolean;
  problems: Problem[];
  started: Month | null;
};
type MapOut = Months & { saved: boolean; count: number; problems: Problem[] };

const stamp = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return `${iso.slice(0, 10).split("-").reverse().join("-")} ${d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
};
const signed = (v: string) => (Number(v) < 0 ? `-${money(-Number(v))}` : money(v));

function downloadProblems(problems: Problem[], name: string) {
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const text = [["Sheet", "Row", "ERPNext Number", "Problem"].map(quote).join(","), ...problems.map((p) => [p.sheet, p.row, p.number, p.problem].map(quote).join(","))].join("\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

export function ErpnextMonthsPage({ companyId }: { companyId: number; session: SignedIn }) {
  const [data, setData] = useState<Months | null>(null);
  const [error, setError] = useState<unknown>("");
  const [file, setFile] = useState<File | null>(null);
  const [checked, setChecked] = useState<Checked | null>(null);
  const [mapOut, setMapOut] = useState<MapOut | null>(null);
  const [working, setWorking] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [removing, setRemoving] = useState<number | null>(null);
  const fileBox = useRef<HTMLInputElement>(null);
  const printing = usePrintMenu({ title: "Entries from ERPNext", scope: data?.company_name ?? "" });

  const reload = useCallback(() => api<Months>(`v1/companies/${companyId}/erpnext-months/`).then(setData, setError), [companyId]);
  useEffect(() => {
    reload();
  }, [reload]);

  const months = data?.months ?? [];
  const busy = months.find((m) => m.status === "importing" || m.status === "removing" || m.status === "stopped") ?? null;
  // A month being imported or removed carries on while the page is open, step by step.
  const running = busy && (busy.status === "importing" || (busy.status === "removing" && !busy.error)) ? busy : null;
  useEffect(() => {
    if (!running) return;
    let stop = false;
    const path = running.status === "removing" ? "remove" : "step";
    api<Month>(`v1/erpnext-months/${running.id}/${path}/`, {}).then(
      (m) => {
        if (stop) return;
        setData((d) => (d ? { ...d, months: d.months.map((x) => (x.id === m.id ? m : x)) } : d));
        if (m.status === "imported" || m.status === "removed") reload();
      },
      (err) => !stop && setError(err),
    );
    return () => {
      stop = true;
    };
  }, [running, reload]);

  const check = async (commit: boolean) => {
    if (!file) return;
    setError("");
    setWorking(commit ? "Starting the import…" : "Checking the file…");
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("commit", commit ? "1" : "0");
      const out = await upload<Checked>(`v1/companies/${companyId}/erpnext-months/`, form);
      setChecked(out);
      if (out.started) {
        setChecked(null);
        setFile(null);
        if (fileBox.current) fileBox.current.value = "";
        await reload();
      }
    } catch (err) {
      setError(err);
    } finally {
      setWorking("");
    }
  };

  const sendMap = async (f: File) => {
    setError("");
    setWorking("Reading the name map…");
    try {
      const form = new FormData();
      form.append("file", f);
      const out = await upload<MapOut>(`v1/companies/${companyId}/erpnext-maps/`, form);
      setMapOut(out);
      setData(out);
    } catch (err) {
      setError(err);
    } finally {
      setWorking("");
    }
  };

  const carryOn = (m: Month, path: "step" | "remove") => {
    setError("");
    api<Month>(`v1/erpnext-months/${m.id}/${path}/`, {}).then(() => reload(), setError);
  };

  const removeMonth = (m: Month) => {
    setRemoving(null);
    carryOn(m, "remove");
  };

  const shown = busy ? busy : null;
  const percent = shown && shown.total ? Math.round(((shown.status === "removing" ? shown.total - shown.posted : shown.done) / shown.total) * 100) : 0;
  return (
    <section className="page">
      <PageHeader
        title="Entries From ERPNext"
        crumbs={[{ label: "Admin › Migration Tools", href: "#/migration" }]}
        sub="Every submitted ERPNext entry, copied as it was posted, one month at a time, oldest first."
        actions={
          <>
            <button type="button" className="secondary" onClick={() => openTab(`#/companies/${companyId}/erpnext-entries`)}>
              ERPNext Entries
            </button>
            {printing.menu(printing.items)}
          </>
        }
      />
      {printing.panel}
      <ErrorNote error={error} />
      <Section title="Import A Month">
        <dl className="kv">
          <div>
            <dt>Company</dt>
            <dd>{data?.company_name ?? "…"}</dd>
          </div>
          <div>
            <dt>Next Month To Import</dt>
            <dd>{data ? (data.next_label ? (months.length ? data.next_label : `The file's own month, from ${data.next_label} on`) : 'Set "Books Beginning From" on the company first') : "…"}</dd>
          </div>
          <div>
            <dt>Month File</dt>
            <dd>
              <input
                ref={fileBox}
                type="file"
                accept=".xlsx"
                disabled={!!busy}
                onChange={(e) => {
                  setFile(e.target.files?.[0] ?? null);
                  setChecked(null);
                }}
              />
            </dd>
          </div>
          <div>
            <dt>Name Maps</dt>
            <dd>
              Warehouses {data?.maps.warehouses ?? 0} {data?.maps.warehouses ? "✓" : ""} · Accounts {data?.maps.accounts ?? 0} {data?.maps.accounts ? "✓" : ""}
              <div>
                <label className="link no-print">
                  Upload Name Map…
                  <input
                    type="file"
                    accept=".xlsx"
                    hidden
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) sendMap(f);
                      e.target.value = "";
                    }}
                  />
                </label>
              </div>
            </dd>
          </div>
        </dl>
        {mapOut && (
          <p className={mapOut.saved ? "ok-note" : "bad-note"}>
            {mapOut.saved ? `Name map saved: ${mapOut.count} names.` : `Name map not saved: ${mapOut.problems.length} rows to fix.`}
          </p>
        )}
        {mapOut && !mapOut.saved && <ProblemTable problems={mapOut.problems} />}
        {working && <p className="small">{working}</p>}
        {busy && (
          <>
            <div className="progress">
              <i style={{ width: `${percent}%` }} />
            </div>
            <p className="progress-text">
              <span>
                {busy.status === "removing"
                  ? `Removing ${busy.label}… ${(busy.total - busy.posted).toLocaleString("en-IN")} of ${busy.total.toLocaleString("en-IN")} entries taken out.`
                  : `Importing ${busy.label}… ${busy.done.toLocaleString("en-IN")} of ${busy.total.toLocaleString("en-IN")} entries.`}{" "}
                You can leave this page; it carries on step by step when you come back.
              </span>
            </p>
            {busy.error && (
              <div className="use-note">
                <p className="bad-note">Stopped at {busy.error}</p>
                <p className="small">Fix the cause (a closed month, a ledger or item), then carry on; or remove the month to take out what came in.</p>
                <div className="buttons">
                  <button type="button" onClick={() => carryOn(busy, busy.status === "removing" ? "remove" : "step")}>
                    Carry On
                  </button>
                  {busy.status === "stopped" && (
                    <button type="button" className="link danger" onClick={() => carryOn(busy, "remove")}>
                      Remove This Month
                    </button>
                  )}
                </div>
              </div>
            )}
          </>
        )}
        {checked && (
          <>
            <p>
              Checked: {checked.entries.toLocaleString("en-IN")} entries.{" "}
              {checked.problems.length === 0 ? (
                <span className="ok-note">All items, parties, ledgers and stores found. Stock never goes below zero.</span>
              ) : (
                <span className="bad-note">{checked.problems.length.toLocaleString("en-IN")} to fix; nothing is imported until every line is right.</span>
              )}
            </p>
            {checked.types.length > 0 && (
              <table className="grid">
                <thead>
                  <tr>
                    <th>ERPNext Type</th>
                    <th className="num">Entries</th>
                    <th>Comes In As</th>
                  </tr>
                </thead>
                <tbody>
                  {checked.types.map(([t, n, as]) => (
                    <tr key={t}>
                      <td>{t}</td>
                      <td className="num">{n.toLocaleString("en-IN")}</td>
                      <td>{as}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {(!checked.has_tb || !checked.has_balance) && (
              <p className="small">
                {!checked.has_tb && 'No "Trial Balance" sheet: the trial balance will not be compared. '}
                {!checked.has_balance && 'No "Stock Balance" sheet: the stock will not be compared.'}
              </p>
            )}
            {checked.problems.length > 0 && <ProblemTable problems={checked.problems} />}
          </>
        )}
        <div className="buttons no-print">
          {checked && checked.problems.length === 0 && checked.entries > 0 ? (
            <button type="button" disabled={!!working || !!busy} onClick={() => check(true)}>
              Import {data?.next_label}
            </button>
          ) : (
            <button type="button" disabled={!file || !!working || !!busy} onClick={() => check(false)}>
              {checked ? "Check Again" : "Check File"}
            </button>
          )}
          {checked && checked.problems.length > 0 && (
            <button type="button" className="link" onClick={() => downloadProblems(checked.problems, `erpnext-${checked.month ?? "month"}-problems.csv`)}>
              Download Check Sheet
            </button>
          )}
        </div>
      </Section>
      <Section title="Months Imported">
        <table className="grid">
          <thead>
            <tr>
              <th>Month</th>
              <th className="num">Entries</th>
              <th className="num">Trial Balance Difference ₹</th>
              <th className="num">Stock Value Difference ₹</th>
              <th className="num">Stock Qty Differences</th>
              <th>Imported On</th>
              <th className="no-print" />
            </tr>
          </thead>
          <tbody>
            {data && months.length === 0 && (
              <tr>
                <td colSpan={7} className="small">
                  No month has been imported yet.
                </td>
              </tr>
            )}
            {months.map((m) => {
              const tb = m.check?.tb;
              const st = m.check?.stock;
              const tbOk = tb && Number(tb.difference) === 0;
              const stOk = st && Number(st.value_difference) === 0;
              return (
                <tr key={m.id}>
                  <td>
                    {m.label}
                    {m.status !== "imported" && <div className="small">{m.status_label}</div>}
                  </td>
                  <td className="num">{(m.status === "imported" ? m.posted : m.done).toLocaleString("en-IN")}</td>
                  <td className={`num ${tb ? (tbOk ? "ok-note" : "bad-note") : ""}`}>{tb ? `${money(tb.difference)}${tbOk ? " ✓" : ""}` : "Not compared"}</td>
                  <td className={`num ${st ? (stOk ? "ok-note" : "bad-note") : ""}`}>{st ? `${signed(st.value_difference)}${stOk ? " ✓" : ""}` : "Not compared"}</td>
                  <td className={`num ${st ? (st.qty_differences ? "bad-note" : "ok-note") : ""}`}>{st ? (st.qty_differences ? `${st.qty_differences} items` : "0 ✓") : ""}</td>
                  <td>{stamp(m.finished_at ?? m.created_at)}</td>
                  <td className="no-print">
                    {m.status === "imported" && (
                      <button type="button" className="link" onClick={() => setOpen(open === m.id ? null : m.id)}>
                        {open === m.id ? "Close Check" : "Open Check"}
                      </button>
                    )}
                    {m.id === data?.latest && (m.status === "imported" || m.status === "stopped") && removing !== m.id && (
                      <button type="button" className="link danger" onClick={() => setRemoving(m.id)}>
                        Remove This Month
                      </button>
                    )}
                    {removing === m.id && (
                      <div className="use-note">
                        <p>
                          <b>Remove {m.label}?</b> Its {m.posted.toLocaleString("en-IN")} entries are cancelled, newest first, and the month can be imported again.
                        </p>
                        <div className="buttons">
                          <button type="button" className="link" onClick={() => setRemoving(null)}>
                            Keep It
                          </button>
                          <button type="button" className="link danger" onClick={() => removeMonth(m)}>
                            Remove {m.label}
                          </button>
                        </div>
                      </div>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="small">The check compares MyERP with ERPNext's own trial balance and stock balance (per store and batch) at the month end. Only the latest month can be removed.</p>
      </Section>
      {open !== null && <CheckDetail month={months.find((m) => m.id === open) ?? null} />}
    </section>
  );
}

function ProblemTable({ problems }: { problems: Problem[] }) {
  return (
    <table className="grid">
      <thead>
        <tr>
          <th>Sheet</th>
          <th className="num">Row</th>
          <th>ERPNext Number</th>
          <th>Problem</th>
        </tr>
      </thead>
      <tbody>
        {problems.slice(0, 200).map((p, i) => (
          <tr key={i}>
            <td>{p.sheet}</td>
            <td className="num">{p.row}</td>
            <td>{p.number}</td>
            <td>{p.problem}</td>
          </tr>
        ))}
        {problems.length > 200 && (
          <tr>
            <td colSpan={4} className="small">
              And {problems.length - 200} more: "Download Check Sheet" has them all.
            </td>
          </tr>
        )}
      </tbody>
    </table>
  );
}

function CheckDetail({ month }: { month: Month | null }) {
  if (!month) return null;
  const tb = month.check?.tb;
  const st = month.check?.stock;
  return (
    <Section title={`Check: ${month.label}`}>
      <h4>Trial Balance</h4>
      {!tb ? (
        <p className="small">The month file had no "Trial Balance" sheet.</p>
      ) : tb.lines.length === 0 ? (
        <p className="ok-note">Every account matches ERPNext ✓</p>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>ERPNext Account</th>
              <th className="num">ERPNext ₹</th>
              <th className="num">MyERP ₹</th>
              <th className="num">Difference ₹</th>
            </tr>
          </thead>
          <tbody>
            {tb.lines.map(([account, erp, mine, diff]) => (
              <tr key={account}>
                <td>{account}</td>
                <td className="num">{signed(erp)}</td>
                <td className="num">{signed(mine)}</td>
                <td className="num bad-note">{signed(diff)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <h4>Stock Balance</h4>
      {!st ? (
        <p className="small">The month file had no "Stock Balance" sheet.</p>
      ) : st.lines.length === 0 ? (
        <p className="ok-note">Every item, store and batch matches ERPNext ✓</p>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>Item Code</th>
              <th>ERPNext Warehouse</th>
              <th>Batch</th>
              <th className="num">ERPNext Qty</th>
              <th className="num">MyERP Qty</th>
              <th className="num">ERPNext Value ₹</th>
              <th className="num">MyERP Value ₹</th>
            </tr>
          </thead>
          <tbody>
            {st.lines.map((x, i) => (
              <tr key={i}>
                <td>{x[0]}</td>
                <td>{x[1]}</td>
                <td>{x[2]}</td>
                <td className="num">{Number(x[3]).toLocaleString("en-IN", { maximumFractionDigits: 3 })}</td>
                <td className="num">{Number(x[4]).toLocaleString("en-IN", { maximumFractionDigits: 3 })}</td>
                <td className="num">{signed(x[5])}</td>
                <td className="num">{signed(x[6])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Section>
  );
}
