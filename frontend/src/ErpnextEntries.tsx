import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { PageHeader } from "./Brand";
import { BatchLink } from "./BatchLink";
import { Combobox } from "./Combobox";
import { longDate, money, rateText } from "./Companies";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList, type EntryPage } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";

/**
 * Admin › Migration Tools › ERPNext Entries (Sidharth chose "faithful copies", 2026-12-02;
 * preview mockups/erpnext-entries/2): every voucher brought over from ERPNext, read only, with
 * ERPNext's own ledger and stock lines, values included. They count in the ledgers, stock and
 * reports like any entry; they are only ever cancelled, when a month is taken out again.
 * Served by core/erpnext_entries.py.
 */

type ItemLine = {
  item: number | null;
  item_number: string;
  item_name: string;
  hsn: string;
  batch: number | null;
  batch_number: string;
  qty: string;
  unit: string;
  rate: string;
  amount: string;
  tax_amount: string;
};
type GlLine = { ledger: number; ledger_name: string; debit: string; credit: string; remarks: string; against: string };
type StockLine = {
  item: number;
  item_number: string;
  item_name: string;
  unit: string;
  location_name: string;
  branch_name: string;
  batch: number | null;
  batch_number: string;
  qty: string;
  value: string;
};
type Entry = {
  id: number;
  company: number;
  doctype: string;
  purpose: string;
  number: string;
  posting_date: string;
  branch_name: string;
  party: number | null;
  party_name: string;
  bill_no: string;
  bill_date: string | null;
  due_date: string | null;
  grand_total: string;
  remarks: string;
  status: string;
  status_label: string;
  cancel_reason: string;
  imported_at: string | null;
  imported_by: string;
  items?: ItemLine[];
  gl?: GlLine[];
  stock?: StockLine[];
};

const base = (companyId: number) => `#/companies/${companyId}/erpnext-entries`;
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const pillClass = (status: string) => (status === "posted" ? "pill on" : "pill");
const kind = (e: Entry) => (e.purpose ? `${e.doctype} (${e.purpose})` : e.doctype);
/** ERPNext's word for who the entry was with, by its type. */
const partyLabel = (doctype: string) =>
  /purchase/i.test(doctype) ? "Supplier" : /sales|delivery/i.test(doctype) ? "Customer" : "Party";
const qty = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const signedQty = (v: string) => (Number(v) > 0 ? `+${qty(v)}` : qty(v));
const amount = (v: string) => (Number(v) ? money(v) : "");

export function ErpnextEntriesPage({ companyId }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <EntryView companyId={companyId} id={view} />;
  return <EntryList companyId={companyId} />;
}

// The list ------------------------------------------------------------------------------------

const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "ERPNext Number", fixed: true, text: (r) => r.number, cell: (r) => <b>{r.number}</b> },
  { key: "doctype", label: "ERPNext Type", standard: true, text: (r) => kind(r), cell: (r) => kind(r) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.posting_date)} ${showDate(r.posting_date)}`, cell: (r) => dmy(r.posting_date) },
  { key: "party", label: "Party", standard: true, text: (r) => r.party_name, cell: (r) => r.party_name },
  { key: "bill_no", label: "Bill No", standard: true, text: (r) => r.bill_no, cell: (r) => r.bill_no },
  { key: "total", label: "Grand Total ₹", standard: true, num: true, total: (r) => Number(r.grand_total), text: (r) => `${r.grand_total} ${money(r.grand_total)}`, cell: (r) => money(r.grand_total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

type ListPage = EntryPage<Entry> & { doctypes?: [string, number][] };

function EntryList({ companyId }: { companyId: number }) {
  const list = useEntryList<Entry>({
    name: "ErpnextEntries",
    list: "erpnext-entries",
    url: `v1/companies/${companyId}/erpnext-entries/`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("ErpnextEntries.selectedId", null);
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const doctypes = (list.data as ListPage | null)?.doctypes ?? [];
  const printing = usePrintMenu({ title: "ERPNext entries", scope: "", load: list.load });
  const open = (id: number) => openTab(`${base(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="ERPNext Entries"
        crumbs={[{ label: "Admin › Migration Tools", href: "#/migration" }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"} brought over from ERPNext, read only, posted as ERPNext posted them.`}
        actions={printing.menu([...printing.items, columns.item])}
      />
      <ErrorNote error={list.error} />
      {printing.panel}
      {columns.panel}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          <div className="row filters no-print">
            <span className="po-view">
              <Combobox
                value={list.search.doctype ?? ""}
                onChange={(v) => list.setSearch({ ...list.search, doctype: v })}
                ariaLabel="ERPNext type"
                options={[{ value: "", label: "Every ERPNext type" }, ...doctypes.map(([d, n]) => ({ value: d, label: `${d} (${n.toLocaleString("en-IN")})` }))]}
              />
            </span>
            {list.filtered && (
              <button type="button" className="link" onClick={() => list.setSearch({})}>
                Clear searches
              </button>
            )}
          </div>
          <table className="pick po-list">
            <thead>
              <ListHeads shown={columns.shown} search={list.search} setSearch={list.setSearch} heading={columns.heading} />
            </thead>
            <tbody>
              {list.data && shown.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length} className="small">
                    {list.filtered ? "No ERPNext entries match." : "No entries have been brought over from ERPNext yet."}
                  </td>
                </tr>
              )}
              {shown.map((r) => (
                <tr
                  key={r.id}
                  tabIndex={0}
                  className={selected?.id === r.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === r.id ? null : r.id)}
                  onDoubleClick={() => open(r.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") open(r.id);
                  }}
                >
                  <Cells shown={columns.shown} row={r} />
                </tr>
              ))}
              <PagedTotalRow shown={columns.shown} data={list.data} show={(n) => money(n)} />
            </tbody>
          </table>
          <Pager data={list.data} noun="entries" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click an entry to see it at the right; double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="ERPNext entry details">
            <SidePanel title={selected.number} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["ERPNext Type", kind(selected)],
                  ["Date", showDate(selected.posting_date)],
                  [partyLabel(selected.doctype), selected.party_name],
                  ["Grand Total", Number(selected.grand_total) ? `₹${money(selected.grand_total)}` : ""],
                  ["Imported", `${showDate(selected.imported_at)}${selected.imported_by ? ` by ${selected.imported_by}` : ""}`],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
              </div>
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One entry -----------------------------------------------------------------------------------

function EntryView({ companyId, id }: { companyId: number; id: number }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const reload = useCallback(() => {
    api<Entry>(`v1/erpnext-entries/${id}/`).then(setE, setError);
  }, [id]);
  useEffect(reload, [reload]);
  const printing = usePrintMenu({ title: e ? `ERPNext Entry ${e.number}` : "ERPNext Entry", scope: "" });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const crumbs = [{ label: "Admin › Migration Tools › ERPNext Entries", href: base(companyId) }];
  if (!e)
    return (
      <section className="page">
        <PageHeader title="ERPNext Entry" crumbs={crumbs} />
        <ErrorNote error={error} />
      </section>
    );
  const items = e.items ?? [];
  const gl = e.gl ?? [];
  const stock = e.stock ?? [];
  const tax = items.some((x) => Number(x.tax_amount));
  const facts: [string, ReactNode][] = [
    ["ERPNext Type", kind(e)],
    ["Number", e.number],
    ["Posting Date", dmy(e.posting_date)],
    ["Status", <span className={pillClass(e.status)}>{e.status_label}</span>],
    [partyLabel(e.doctype), e.party_name],
    ["Bill No", e.bill_no],
    ["Bill Date", dmy(e.bill_date)],
    ["Due Date", dmy(e.due_date)],
    ["Store", e.branch_name],
    ["Grand Total", Number(e.grand_total) ? `₹ ${money(e.grand_total)}` : ""],
    ["Imported", `${dmy(e.imported_at)}${e.imported_by ? ` by ${e.imported_by}` : ""}`],
    ["Remarks", e.remarks],
  ];
  return (
    <section className="page">
      <PageHeader
        title={`ERPNext Entry ${e.number}`}
        sub={`${kind(e)} brought from ERPNext · read only`}
        crumbs={crumbs}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printing.items} />
          </>
        }
      />
      {printing.panel}
      <div className="doc-page">
        <div className="side-main">
          {e.status === "cancelled" && <p className="use-note">Cancelled{e.cancel_reason ? `: ${e.cancel_reason}` : ""}. Its ledger and stock lines no longer count.</p>}
          <Fold title="Entry" open>
            <dl className="kv">
              {facts
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
          </Fold>
          {items.length > 0 && (
            <Fold title="Items" open>
              <table className="grid">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Batch</th>
                    <th className="num">Qty</th>
                    <th>Unit</th>
                    <th className="num">Rate ₹</th>
                    <th className="num">Amount ₹</th>
                    {tax && <th className="num">GST ₹</th>}
                  </tr>
                </thead>
                <tbody>
                  {items.map((x, i) => (
                    <tr key={i}>
                      <td>
                        {x.item_name}
                        <div className="small">
                          {x.item_number}
                          {x.hsn && ` · HSN ${x.hsn}`}
                        </div>
                      </td>
                      <td>
                        <BatchLink id={x.batch} number={x.batch_number} />
                      </td>
                      <td className="num">{qty(x.qty)}</td>
                      <td>{x.unit}</td>
                      <td className="num">{rateText(x.rate)}</td>
                      <td className="num">{money(x.amount)}</td>
                      {tax && <td className="num">{amount(x.tax_amount)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          {gl.length > 0 && (
            <Fold title="Ledger Posting (as in ERPNext)" open>
              <table className="grid">
                <thead>
                  <tr>
                    <th>Ledger</th>
                    <th className="num">Debit ₹</th>
                    <th className="num">Credit ₹</th>
                  </tr>
                </thead>
                <tbody>
                  {gl.map((x, i) => (
                    <tr key={i}>
                      <td>
                        {x.ledger_name}
                        {x.remarks && <div className="small">{x.remarks}</div>}
                      </td>
                      <td className="num">{amount(x.debit)}</td>
                      <td className="num">{amount(x.credit)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          {stock.length > 0 && (
            <Fold title="Stock Entries (as in ERPNext)" open>
              <table className="grid">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Store</th>
                    <th>Batch</th>
                    <th className="num">Qty</th>
                    <th className="num">Value ₹</th>
                  </tr>
                </thead>
                <tbody>
                  {stock.map((x, i) => (
                    <tr key={i}>
                      <td>{x.item_name}</td>
                      <td>{x.location_name}</td>
                      <td>
                        <BatchLink id={x.batch} number={x.batch_number} />
                      </td>
                      <td className="num">
                        {signedQty(x.qty)} {x.unit}
                      </td>
                      <td className="num">{money(x.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
        </div>
        <DocSide type="erpnext_entry" id={e.id}>
          <SidePanel title="About This Entry">
            <SideRows
              rows={[
                ["Brought From", "ERPNext"],
                ["Changes", "None: it stays as ERPNext posted it"],
              ]}
            />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
