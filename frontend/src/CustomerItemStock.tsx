import { Fragment, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type PrintSheet } from "./Exchange";
import { useItemSearch } from "./ItemSearch";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";
import { BatchLink } from "./BatchLink";
import { openTab } from "./Master";
import { excelItem } from "./PurchaseReports";
import { dmy } from "./Reports";
import { Cells, useColumns, type Column } from "./Columns";

/** Reports › Stock › Customer Item Stock Report (Sidharth, 2026-12-05, mockups/customer-stock-report):
 * for one customer, the stock on a day of every item marked with them (white-label packs and their
 * "Customer Provided" goods), in all group companies together, item and batch, by Item Group. */

type Line = {
  id: number;
  item_number: string;
  name: string;
  customer_code: string;
  group: string;
  batch_id: number | null;
  batch: string;
  qty: string;
  unit: string;
};
type Data = { customer: string; on: string; groups: { group: string; lines: Line[] }[] };

const itemLink = (r: Line) => (
  <a
    href={`#/items?open=${r.id}`}
    onClick={(e) => {
      if (e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      openTab(`#/items?open=${r.id}`);
    }}
  >
    {r.item_number}
  </a>
);
/** The report's columns; "Choose Columns…" picks and orders them for each person (Sidharth,
 * 2026-12-22), and print and Excel follow. The scheduled email keeps every column. */
const COLUMNS: (Column<Line> & { out: (r: Line) => string })[] = [
  { key: "item_number", label: "Item Code", fixed: true, cell: itemLink, out: (r) => r.item_number },
  { key: "name", label: "Item Name", standard: true, cell: (r) => r.name, out: (r) => r.name },
  { key: "customer_code", label: "Customer Item Code", standard: true, cell: (r) => r.customer_code, out: (r) => r.customer_code },
  { key: "group", label: "Item Group", standard: true, cell: (r) => r.group, out: (r) => r.group },
  { key: "batch", label: "Batch No", standard: true, cell: (r) => <BatchLink id={r.batch_id} number={r.batch} />, out: (r) => r.batch },
  { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => <b>{r.qty}</b>, out: (r) => r.qty },
  { key: "unit", label: "Unit", standard: true, cell: (r) => r.unit, out: (r) => r.unit },
];
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function CustomerItemStockPage(_props: { companyId: number }) {
  const [customer, setCustomer] = useKept("CustomerItemStock.customer", "");
  const [on, setOn] = useKept("CustomerItemStock.on", iso(new Date()));
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>(null);
  const { items: customers, onType } = useItemSearch<{ id: number; name: string; customer_number: string }>("v1/parties/?side=customer", [customer]);
  useEffect(() => {
    setData(null);
    setError(null);
    if (!customer || !on) return;
    api<Data>(`v1/customer-item-stock/?customer=${customer}&on=${on}`).then(setData, setError);
  }, [customer, on]);
  const columns = useColumns<Line>("customer-item-stock", COLUMNS, { sort: false });
  const shown = columns.shown as typeof COLUMNS;
  const scope = data ? `${data.customer} · as on ${dmy(data.on)} · all group companies` : "";
  const read = (): PrintSheet["sheets"] =>
    (data?.groups ?? []).map((g) => ({
      title: g.group,
      columns: shown.map((c) => c.label),
      rows: g.lines.map((r) => shown.map((c) => c.out(r))),
      right: shown.map((c) => !!c.num),
      text: shown.map((c, i) => (["item_number", "customer_code", "batch"].includes(c.key) ? i : -1)).filter((i) => i >= 0),
    }));
  const print = usePrintMenu({ title: "Customer Item Stock Report", scope, read });
  const menu = [...print.items, excelItem("Customer Item Stock Report", scope, () => Promise.resolve(read()), setError)];
  // "Schedule Email…": this customer's report mailed on a schedule, to their contacts (Sidharth, 2026-12-06).
  const customerName = customers.find((c) => String(c.id) === customer)?.name ?? data?.customer ?? "";
  const scheduleParams = useMemo(() => ({ customer }), [customer]);
  const schedule = useScheduleEmail({ report: "customer-item-stock", title: "Customer Item Stock Report", company: null, params: scheduleParams, settings: `Customer: ${customerName}` }, !!customer);
  const count = data?.groups.reduce((n, g) => n + g.lines.length, 0) ?? 0;
  return (
    <section className="page">
      <PageHeader
        title="Customer Item Stock Report"
        sub="The stock on a day of every item marked with a customer (their white-label packs and their own goods held with us), in all group companies together, item and batch."
        actions={
          <>
            <ActionsMenu items={[...menu, schedule.item, columns.item]} />
            {schedule.panel}
          </>
        }
      />
      {print.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Customer
            <Combobox
              ariaLabel="Customer"
              value={customer}
              onChange={setCustomer}
              placeholder="Type to search customers…"
              onType={onType}
              options={customers.map((c) => ({ value: String(c.id), label: c.customer_number ? `${c.name} (${c.customer_number})` : c.name }))}
            />
          </label>
          <label>
            As On
            <input type="date" value={on} max="9999-12-31" onChange={(e) => setOn(e.target.value)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {!customer && <p className="small">Pick a customer to see their items.</p>}
      {data && (
        <Section title={`${data.customer} · as on ${dmy(data.on)}`}>
          {count === 0 ? (
            <p className="small">
              No stock of items marked with this customer on this day. Mark their white-label items with "Stock Report Customer" on the item; their "Customer
              Provided" items count by themselves.
            </p>
          ) : (
            <table className="report" data-title="Customer Item Stock Report">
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
                {data.groups.map((g) => (
                  <Fragment key={g.group}>
                    <tr className="report-group">
                      <td colSpan={shown.length}>{g.group}</td>
                    </tr>
                    {g.lines.map((r) => (
                      <tr key={`${r.id}-${r.batch_id ?? ""}`}>
                        <Cells shown={shown} row={r} />
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </table>
          )}
        </Section>
      )}
    </section>
  );
}
