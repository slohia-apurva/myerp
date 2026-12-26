import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { useScheduleEmail } from "./ReportSchedules";
import { dmy, rupees } from "./Reports";

/** Reports › Sales › Customer-wise › Customers Gone Quiet (Sidharth, 2026-12-16, preview mockups/customers-gone-quiet/1). */

type Row = {
  id: number;
  name: string;
  salesman: string;
  salesman_user: number | null;
  last: string;
  days: number;
  gap: number;
  orders: number;
  overdue: string;
  sales: string;
  used: string;
};
type Summary = {
  quiet: number;
  buying: number;
  sales: string;
  slowing: number;
  slowing_pct: string;
  lost: number;
  new: number;
  by_salesman: { salesman: string; customers: number; sales: string }[];
  also: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; salesmen: Pick[]; groups: Pick[]; as_on: string; summary: Summary; totals: { sales: string } };

const TIMES = [
  { value: "1.5", label: "1.5× usual gap" },
  { value: "2", label: "2× usual gap" },
  { value: "3", label: "3× usual gap" },
];
const ALSO_PILL: Record<string, string> = { slowing: "warn", lost: "", new: "on" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const whole = (v: string) => rupees(v).replace(/\.00$/, "");

/** "Share With <salesman>": shares the customer's ledger with the salesman (bell notice, their home page). */
function ShareButton({ row }: { row: Row }) {
  const [state, setState] = useState<"" | "busy" | "done">("");
  const [error, setError] = useState("");
  if (!row.salesman) return <span className="small">No salesman</span>;
  if (!row.salesman_user)
    return (
      <span className="small" title="This salesman has no user to sign in with">
        {row.salesman} has no sign-in
      </span>
    );
  if (state === "done") return <span className="small">Shared with {row.salesman} ✓</span>;
  const share = () => {
    setState("busy");
    setError("");
    api("v1/shares/", { type: "ledger", id: row.id, user: row.salesman_user }).then(
      () => setState("done"),
      (e: unknown) => {
        const text = e instanceof Error ? e.message : String(e);
        if (text.startsWith("Already shared")) setState("done");
        else {
          setState("");
          setError(text);
        }
      },
    );
  };
  return (
    <>
      <button type="button" className="secondary" disabled={state === "busy"} onClick={share}>
        Share With {row.salesman}
      </button>
      {error && <div className="small late">{error}</div>}
    </>
  );
}

/** Reports › Sales › Customers Gone Quiet: customers past their usual gap between orders. */
export function CustomersGoneQuietPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("CustomersQuiet.as_on", today());
  const [times, setTimes] = useKept("CustomersQuiet.times", "2");
  const [least, setLeast] = useKept("CustomersQuiet.min", "50000");
  const [salesman, setSalesman] = useKept("CustomersQuiet.salesman", "");
  const [group, setGroup] = useKept("CustomersQuiet.group", "");
  const [page, setPage] = useKept("CustomersQuiet.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "customer",
        label: "Customer",
        fixed: true,
        search: "customer_text",
        cell: (r) => (
          <a
            href={`#/companies/${companyId}/ledgers?open=${r.id}`}
            onClick={(e) => {
              e.preventDefault();
              openTab(`#/companies/${companyId}/ledgers?open=${r.id}`);
            }}
          >
            {r.name}
          </a>
        ),
        text: (r) => r.name,
      },
      { key: "salesman", label: "Salesman", standard: true, search: "salesman_name", cell: (r) => r.salesman, text: (r) => r.salesman },
      { key: "last", label: "Last Order", standard: true, nowrap: true, cell: (r) => dmy(r.last), text: (r) => dmy(r.last) },
      { key: "days", label: "Days Since", standard: true, num: true, cell: (r) => <span className="late">{r.days}</span>, text: (r) => String(r.days) },
      { key: "gap", label: "Usual Gap (Days)", standard: true, num: true, cell: (r) => r.gap, text: (r) => String(r.gap) },
      { key: "overdue", label: "Overdue By", standard: true, num: true, cell: (r) => <b>{r.overdue}×</b>, text: (r) => `${r.overdue}×` },
      { key: "orders", label: "Orders (12 Months)", num: true, cell: (r) => r.orders, text: (r) => String(r.orders) },
      { key: "sales", label: "Last 12 Months ₹", standard: true, num: true, cell: (r) => rupees(r.sales), text: (r) => rupees(r.sales) },
      { key: "used", label: "Used to Buy", standard: true, search: "items_text", cell: (r) => r.used, text: (r) => r.used },
      { key: "action", label: "Action", standard: true, sort: false, cell: (r) => <ShareButton key={r.id} row={r} />, text: () => "" },
    ],
    [companyId],
  );
  const columns = useColumns<Row>("customers-gone-quiet", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("CustomersQuiet", shown, setPage);

  const choices = useMemo(() => {
    const q: Record<string, string> = { times };
    if (least.trim() !== "") q.min = least.replace(/,/g, "");
    if (salesman) q.salesman = salesman;
    if (group) q.group = group;
    if (columns.sort) q.sort = columns.sort;
    return q;
  }, [times, least, salesman, group, columns.sort]);
  const filters = useMemo(() => {
    const q = new URLSearchParams(choices);
    if (asOn) q.set("as_on", asOn);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [choices, asOn, searches]);
  const url = `v1/companies/${companyId}/customers-gone-quiet/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Customers Gone Quiet";
  const scope = [data?.company_name, `as on ${dmy(asOn) || "today"}`].filter(Boolean).join(" · ");
  const printed = shown.filter((c) => c.key !== "action");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${url}?${filters}&all=1`);
    const rows = d.results.map((r) => printed.map((c) => c.text(r)));
    return [{ title, columns: printed.map((c) => c.label), rows, text: printed.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: printed.map((c) => !!c.num) }];
  }, [url, filters, printed]);
  const pdfUrl = (download = false) => `${API_ROOT}/${url}pdf/?${filters}${download ? "&download=1" : ""}`;
  const salesmanName = data?.salesmen.find((x) => String(x.id) === salesman)?.name;
  const groupName = data?.groups.find((x) => String(x.id) === group)?.name;
  const schedule = useScheduleEmail({
    report: "customers-gone-quiet",
    title,
    company: companyId,
    params: choices,
    settings: [
      TIMES.find((t) => t.value === times)?.label ?? "",
      `Yearly sales ₹${whole(choices.min ?? "50000")} and more`,
      salesmanName ? `Salesman: ${salesmanName}` : "",
      groupName ? `Customer Group: ${groupName}` : "",
    ]
      .filter(Boolean)
      .join(" · "),
  });
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
    schedule.item,
  ];
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: customers who have not ordered for much longer than they usually do, with what they used to buy and their salesman.`}
        actions={
          <>
            <ActionsMenu items={menu} />
            {schedule.panel}
          </>
        }
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => change(setAsOn)(e.target.value)} />
          </label>
          <label>
            Quiet When
            <Combobox ariaLabel="Quiet When" options={TIMES} value={times} onChange={(v) => change(setTimes)(v || "2")} />
          </label>
          <label>
            Min Yearly Sales ₹
            <input inputMode="numeric" value={least} onChange={(e) => change(setLeast)(e.target.value)} />
          </label>
          <label>
            Salesman
            <Combobox ariaLabel="Salesman" options={options(data?.salesmen)} value={salesman} empty="All" onChange={change(setSalesman)} />
          </label>
          <label>
            Customer Group
            <Combobox ariaLabel="Customer Group" options={options(data?.groups)} value={group} empty="All" onChange={change(setGroup)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className={`stat ${s.quiet ? "bad" : ""}`}>
            <span className="stat-label">Gone Quiet</span>
            <span className="stat-value">{s.quiet}</span>
            <span className="stat-note">of {plural(s.buying, "buying customer", "buying customers")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Their Sales ₹</span>
            <span className="stat-value">{whole(s.sales)}</span>
            <span className="stat-note">last 12 months</span>
          </div>
          <div className={`stat ${s.slowing ? "warn" : ""}`}>
            <span className="stat-label">Slowing</span>
            <span className="stat-value">{s.slowing}</span>
            <span className="stat-note">{s.slowing_pct}% on last year</span>
          </div>
          <div className="stat">
            <span className="stat-label">Lost Items</span>
            <span className="stat-value">{s.lost}</span>
            <span className="stat-note">customer stopped an item</span>
          </div>
          <div className="stat">
            <span className="stat-label">New This Quarter</span>
            <span className="stat-value">{s.new}</span>
          </div>
        </div>
      )}
      <Section title="Customers">
        <div className="report-scroll">
          <table className="report pick" data-title="Customers">
            <thead>
              <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
              <tr>
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : c.key === "action" ? "no-print" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data && data.results.length === 0 && (
                <tr>
                  <td colSpan={shown.length} className="small">
                    {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No customer has gone quiet. Every regular customer ordered within their usual gap."}
                  </td>
                </tr>
              )}
              {data?.results.map((r) => (
                <tr key={r.id}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : c.key === "action" ? "no-print" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
              ))}
              {data && data.results.length > 0 && (
                <tr className="report-total">
                  {shown.map((c, i) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {i === 0 ? `Total: ${plural(data.count, "customer", "customers")}` : c.key === "sales" ? rupees(data.totals.sales) : ""}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pager data={data} noun="customers" onPage={setPage} />
      </Section>
      {s && (
        <div className="tds-boxes">
          <Section title="Gone Quiet by Salesman">
            <table className="report">
              <thead>
                <tr>
                  <th>Salesman</th>
                  <th className="num">Customers</th>
                  <th className="num">Their Yearly Sales ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_salesman.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      No customer has gone quiet.
                    </td>
                  </tr>
                )}
                {s.by_salesman.map((x) => (
                  <tr key={x.salesman}>
                    <td>{x.salesman}</td>
                    <td className="num">{x.customers}</td>
                    <td className="num">{rupees(x.sales)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <Section title="Also">
            <table className="report watch">
              <tbody>
                {s.also.length === 0 && (
                  <tr>
                    <td className="small">Nothing else to watch.</td>
                  </tr>
                )}
                {s.also.map((w, i) => (
                  <tr key={`${w.kind}-${i}`}>
                    <td className="nowrap">
                      <span className={`pill ${ALSO_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        "Usual Gap" is the middle (median) number of days between this customer's orders in the 12 months up to "As On" (at least 3 orders). "Overdue By" is days since the last order ÷ usual gap.
        "Last 12 Months" is what was invoiced, less credit notes, before GST. "Share With" shares the customer with the salesman, who gets a bell notice and sees the customer on their home page.
        "Schedule Email…" can mail this list, for example weekly to each salesman.
      </p>
    </section>
  );
}
