import { Fragment, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type PrintSheet } from "./Exchange";
import { useItemSearch } from "./ItemSearch";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";
import { openTab } from "./Master";
import { excelItem } from "./PurchaseReports";
import { dmy } from "./Reports";
import { Cells, useColumns, type Column } from "./Columns";

/** Reports › Stock › Customer Item Summary (Sidharth, 2026-12-05, preview
 * mockups/customer-stock-report/8): for one customer and a period, every item marked with them,
 * in all group companies together, grouped by Item Group, with opening stock, inwards, outwards
 * and closing stock. Moves inside the group are left out of inwards and outwards. */

type Line = {
  id: number;
  item_number: string;
  name: string;
  customer_code: string;
  group: string;
  opening: string;
  inwards: string;
  outwards: string;
  closing: string;
  unit: string;
};
type Data = { customer: string; from: string; to: string; groups: { group: string; lines: Line[] }[] };

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function lastMonth(): [string, string] {
  const now = new Date();
  return [iso(new Date(now.getFullYear(), now.getMonth() - 1, 1)), iso(new Date(now.getFullYear(), now.getMonth(), 0))];
}

export function CustomerItemSummaryPage({ companyId }: { companyId: number }) {
  const [customer, setCustomer] = useKept("CustomerItemSummary.customer", "");
  const [from, setFrom] = useKept("CustomerItemSummary.from", lastMonth()[0]);
  const [to, setTo] = useKept("CustomerItemSummary.to", lastMonth()[1]);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>(null);
  const { items: customers, onType } = useItemSearch<{ id: number; name: string; customer_number: string }>("v1/parties/?side=customer", [customer]);
  useEffect(() => {
    setData(null);
    setError(null);
    if (!customer || !from || !to) return;
    api<Data>(`v1/customer-item-summary/?customer=${customer}&from=${from}&to=${to}`).then(setData, setError);
  }, [customer, from, to]);
  // The report's columns; "Choose Columns…" picks and orders them for each person (Sidharth,
  // 2026-12-22), and print and Excel follow. The scheduled email keeps every column.
  const ledger = (r: Line, text: string) => <a href={`#/companies/${companyId}/stock-ledger?item=${r.id}&from=${data?.from ?? ""}&to=${data?.to ?? ""}`}>{text}</a>;
  const all: (Column<Line> & { out: (r: Line) => string })[] = [
    {
      key: "item_number",
      label: "Item Code",
      fixed: true,
      cell: (r) => (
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
      ),
      out: (r) => r.item_number,
    },
    { key: "name", label: "Item Name", standard: true, cell: (r) => r.name, out: (r) => r.name },
    { key: "customer_code", label: "Customer Item Code", standard: true, cell: (r) => r.customer_code, out: (r) => r.customer_code },
    { key: "group", label: "Item Group", standard: true, cell: (r) => r.group, out: (r) => r.group },
    { key: "opening", label: "Opening Stock", standard: true, num: true, cell: (r) => r.opening, out: (r) => r.opening },
    { key: "inwards", label: "Inwards", standard: true, num: true, cell: (r) => ledger(r, r.inwards), out: (r) => r.inwards },
    { key: "outwards", label: "Outwards", standard: true, num: true, cell: (r) => ledger(r, r.outwards), out: (r) => r.outwards },
    { key: "closing", label: "Closing Stock", standard: true, num: true, cell: (r) => <b>{r.closing}</b>, out: (r) => r.closing },
    { key: "unit", label: "Unit", standard: true, cell: (r) => r.unit, out: (r) => r.unit },
  ];
  const columns = useColumns<Line>("customer-item-summary", all, { sort: false });
  const shown = columns.shown as typeof all;
  const scope = data ? `${data.customer} · ${dmy(data.from)} to ${dmy(data.to)} · all group companies` : "";
  const read = (): PrintSheet["sheets"] =>
    (data?.groups ?? []).map((g) => ({
      title: g.group,
      columns: shown.map((c) => c.label),
      rows: g.lines.map((r) => shown.map((c) => c.out(r))),
      right: shown.map((c) => !!c.num),
      text: shown.map((c, i) => (["item_number", "customer_code"].includes(c.key) ? i : -1)).filter((i) => i >= 0),
    }));
  const print = usePrintMenu({ title: "Customer Item Summary", scope, read });
  const menu = [...print.items, excelItem("Customer Item Summary", scope, () => Promise.resolve(read()), setError)];
  // "Schedule Email…": this customer's report mailed on a schedule, to their contacts (Sidharth, 2026-12-06).
  const customerName = customers.find((c) => String(c.id) === customer)?.name ?? data?.customer ?? "";
  const scheduleParams = useMemo(() => ({ customer }), [customer]);
  const schedule = useScheduleEmail({ report: "customer-item-summary", title: "Customer Item Summary", company: null, params: scheduleParams, settings: `Customer: ${customerName}` }, !!customer);
  const count = data?.groups.reduce((n, g) => n + g.lines.length, 0) ?? 0;
  return (
    <section className="page">
      <PageHeader
        title="Customer Item Summary"
        sub="Opening stock, inwards, outwards and closing stock of the items marked with a customer, in all group companies together. Transfers inside the group are left out of inwards and outwards."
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
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => setTo(e.target.value)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {!customer && <p className="small">Pick a customer to see their items.</p>}
      {data && (
        <Section title={`${data.customer} · ${dmy(data.from)} to ${dmy(data.to)}`}>
          {count === 0 ? (
            <p className="small">
              No stock of items marked with this customer. Mark their white-label items with "Stock Report Customer" on the item; their "Customer
              Provided" items count by themselves.
            </p>
          ) : (
            <table className="report" data-title="Customer Item Summary">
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
                      <tr key={r.id}>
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
