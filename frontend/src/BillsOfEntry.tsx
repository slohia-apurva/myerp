import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, creatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { useItemSearch } from "./ItemSearch";
import { Pager } from "./Pager";
import { LedgerPosting } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections } from "./Connections";

/** Entry › Purchase › Bill of Entry (Sidharth, 2026-12-04, previews mockups/bill-of-entry/1-2): the customs
 * bill of entry of an import goods receipt. Its duties (BCD, SWS, other) go onto the cost of the batches still
 * in stock (the rest to "Purchase Price Difference"); import IGST is input credit; "Customs Duty Payable" (we
 * paid the challan) or the CHA's ledger is credited. Served by buying/bills_of_entry.py. */

type Line = {
  receipt_line: number;
  receipt_number: string;
  item_name: string;
  item_number?: string;
  hsn: string;
  unit_name: string;
  to_clear: string;
  qty: string;
  fc_value: string;
  fc_rate?: string;
  assessable?: string;
  bcd_rate: string;
  bcd?: string;
  sws?: string;
  other_duty: string;
  igst_rate: string;
  igst?: string;
  stock_difference?: string;
  price_difference?: string;
};
type Entry = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  branch: number;
  branch_name: string;
  boe_no: string;
  boe_date: string | null;
  port_code: string;
  boe_type: string;
  boe_type_label: string;
  currency: string;
  customs_rate: string | null;
  paid_by: string;
  paid_by_label: string;
  cha: number | null;
  cha_name: string;
  challan_no: string;
  challan_date: string | null;
  notes: string;
  assessable_total: string;
  duty_total: string;
  igst_total: string;
  total: string;
  receipts: { id: number; number: string }[];
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  lines?: Line[];
};
type DraftFrom = { supplier: number; supplier_name: string; branch: number; branch_name: string; currency: string; receipt_rate: string; lines: Line[] };

const base = (companyId: number) => `#/companies/${companyId}/bills-of-entry`;
const crumb = "Entry › Purchase › Bill of Entry";
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const num = (v: string | number | null | undefined) => {
  const n = Number(String(v ?? "").replace(/,/g, ""));
  return Number.isFinite(n) ? n : 0;
};
const r2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const TYPES = [{ value: "home", label: "Home Consumption" }];
const PAID_BY = [
  { value: "us", label: "Us, by ICEGATE challan" },
  { value: "cha", label: "Our CHA" },
];
/** "Print ▾": the bill of entry as a PDF made on the server, in the one print tab or downloaded. */
const pdf = (id: number, download = false) => openTab(`/api/v1/bills-of-entry/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Bill of Entry", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function BillsOfEntryPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.user.is_owner || session.permissions.includes(`purchase.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} canSubmit={can("submit")} mayAddMasters={session.user.is_owner || session.permissions.includes("masters.edit")} />;
  if (view > 0) return <EntryView companyId={companyId} id={view} can={can} />;
  return <EntryList companyId={companyId} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "BOE Entry No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "boe_no", label: "Bill of Entry No", standard: true, nowrap: true, text: (r) => r.boe_no, cell: (r) => r.boe_no },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.boe_date)} ${showDate(r.boe_date)}`, cell: (r) => dmy(r.boe_date) },
  { key: "port", label: "Port", standard: true, nowrap: true, text: (r) => r.port_code, cell: (r) => r.port_code },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "receipts", label: "Goods Receipts", standard: true, text: (r) => r.receipts.map((x) => x.number).join(", "), cell: (r) => r.receipts.map((x) => x.number).join(", ") },
  { key: "duty", label: "Duty ₹", standard: true, num: true, total: (r) => num(r.duty_total), text: (r) => `${r.duty_total} ${money(r.duty_total)}`, cell: (r) => money(r.duty_total) },
  { key: "igst", label: "IGST ₹", standard: true, num: true, total: (r) => num(r.igst_total), text: (r) => `${r.igst_total} ${money(r.igst_total)}`, cell: (r) => money(r.igst_total) },
  { key: "total", label: "Paid to Customs ₹", standard: true, num: true, total: (r) => num(r.total), text: (r) => `${r.total} ${money(r.total)}`, cell: (r) => money(r.total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function EntryList({ companyId }: { companyId: number }) {
  const [view, setView] = useKept("BillsOfEntry.view", () => listStart("submitted").view);
  const list = useEntryList<Entry>({ name: "BillsOfEntry", list: "bills-of-entry", url: `v1/companies/${companyId}/bills-of-entry/?view=${view}`, all: COLUMNS, start: listStart("").search });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("BillsOfEntry.selectedId", null);
  useCreated("bill_of_entry_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Bills of entry: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Bill of Entry"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "bill of entry" : "bills of entry"}. New ones are made from an import Goods Receipt's "Create ▾".`}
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
                value={view}
                onChange={(v) => {
                  setView(v);
                  list.setPage(1);
                }}
                ariaLabel="Show"
                options={VIEWS}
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
                    No bills of entry match.
                  </td>
                </tr>
              )}
              {shown.map((r) => (
                <tr
                  key={r.id}
                  tabIndex={0}
                  className={selected?.id === r.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === r.id ? null : r.id)}
                  onDoubleClick={() => openTab(`${base(companyId)}?view=${r.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openTab(`${base(companyId)}?view=${r.id}`);
                  }}
                >
                  <Cells shown={columns.shown} row={r} />
                </tr>
              ))}
            </tbody>
            <PagedTotalRow shown={columns.shown} data={list.data} show={money} />
          </table>
          <Pager data={list.data} noun="bills of entry" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a bill of entry to see it at the right; double-click or press Enter to open it.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Bill of entry details">
            <SidePanel title={selected.number || "Draft bill of entry"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Bill of Entry", `${selected.boe_no} · ${selected.port_code}`],
                  ["Date", showDate(selected.boe_date)],
                  ["Supplier", selected.supplier_name],
                  ["Duty", `₹${money(selected.duty_total)}`],
                  ["IGST", `₹${money(selected.igst_total)}`],
                  ["Paid By", selected.paid_by_label + (selected.cha_name ? ` (${selected.cha_name})` : "")],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="bill_of_entry" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The duties table ------------------------------------------------------------------------------

type Draft = Line & { fixed: { bcd: boolean; sws: boolean; igst: boolean; assessable: boolean } };

/** Each line's duties as the server works them out, unless an amount was typed as assessed. */
function worked(l: Draft, rate: string) {
  const fcRate = l.fc_rate ? num(l.fc_rate) : num(l.qty) ? num(l.fc_value) / num(l.qty) : 0;
  const fc = r2(fcRate * num(l.qty));
  const assessable = l.fixed.assessable ? num(l.assessable) : r2(fc * num(rate));
  const bcd = l.fixed.bcd ? num(l.bcd) : r2((assessable * num(l.bcd_rate)) / 100);
  const sws = l.fixed.sws ? num(l.sws) : r2(bcd * 0.1);
  const other = num(l.other_duty);
  const igst = l.fixed.igst ? num(l.igst) : r2(((assessable + bcd + sws + other) * num(l.igst_rate)) / 100);
  return { fc, assessable, bcd, sws, other, igst };
}

function DutiesTable({ lines, currency }: { lines: Line[]; currency: string }) {
  const sum = (k: keyof Line) => r2(lines.reduce((n, l) => n + num(l[k] as string), 0));
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th>Item</th>
            <th className="num">Qty</th>
            <th className="num">Value {currency}</th>
            <th className="num">Assessable ₹</th>
            <th className="num">BCD %</th>
            <th className="num">BCD ₹</th>
            <th className="num">SWS ₹</th>
            <th className="num">Other Duty ₹</th>
            <th className="num">IGST %</th>
            <th className="num">IGST ₹</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={l.receipt_line}>
              <td>{i + 1}</td>
              <td className="po-item">
                <b>{l.item_name}</b>
                <span className="small">
                  {l.item_number && `${l.item_number} · `}CTH {l.hsn} · {l.receipt_number}
                  {(num(l.stock_difference) || num(l.price_difference)) > 0 &&
                    ` · duty ₹${money(l.stock_difference ?? "0")} to stock on hand${num(l.price_difference) ? `, ₹${money(l.price_difference ?? "0")} to Purchase Price Difference` : ""}`}
                </span>
              </td>
              <td className="num nowrap">
                {Number(l.qty)} {l.unit_name}
              </td>
              <td className="num">{money(l.fc_value)}</td>
              <td className="num">{money(l.assessable ?? "0")}</td>
              <td className="num">{Number(l.bcd_rate)}</td>
              <td className="num">{money(l.bcd ?? "0")}</td>
              <td className="num">{money(l.sws ?? "0")}</td>
              <td className="num">{money(l.other_duty)}</td>
              <td className="num">{Number(l.igst_rate)}</td>
              <td className="num">{money(l.igst ?? "0")}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={3}>Total</td>
            <td className="num">{money(sum("fc_value"))}</td>
            <td className="num">{money(sum("assessable"))}</td>
            <td />
            <td className="num">{money(sum("bcd"))}</td>
            <td className="num">{money(sum("sws"))}</td>
            <td className="num">{money(sum("other_duty"))}</td>
            <td />
            <td className="num">{money(sum("igst"))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function TotalsTable({ duty, igst }: { duty: number | string; igst: number | string }) {
  return (
    <table className="grid totals-box">
      <tbody>
        <tr>
          <td>Customs Duty (BCD + SWS + Other)</td>
          <td className="num">{money(String(duty))}</td>
        </tr>
        <tr>
          <td>IGST on Import</td>
          <td className="num">{money(String(igst))}</td>
        </tr>
        <tr>
          <td>
            <b>Total Paid to Customs</b>
          </td>
          <td className="num">
            <b>{money(String(r2(num(duty) + num(igst))))}</b>
          </td>
        </tr>
      </tbody>
    </table>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab(props: { companyId: number; form: string; canSubmit: boolean; mayAddMasters: boolean }) {
  const { companyId, form } = props;
  const [entry, setEntry] = useState<Entry | null>(null);
  const [from, setFrom] = useState<DraftFrom | null>(null);
  const [error, setError] = useState<unknown>("");
  const receipt = hashParam("receipt");
  useEffect(() => {
    if (form !== "new") {
      api<Entry>(`v1/bills-of-entry/${Number(form)}/`).then(setEntry, setError);
      return;
    }
    if (!receipt) {
      setError('Make a bill of entry from an import Goods Receipt: open it and click "Create ▾ › Bill of Entry".');
      return;
    }
    api<DraftFrom>(`v1/companies/${companyId}/bills-of-entry/draft-from/?receipt=${receipt}`).then(setFrom, setError);
  }, [companyId, form, receipt]);
  const title = form === "new" ? "New Bill of Entry" : "Edit Bill of Entry";
  const shell = (msg?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: crumb, href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form === "new" ? !from : !entry) return shell();
  if (entry && entry.status !== "draft") return shell("A submitted bill of entry cannot be changed. Cancel it and make a new one.");
  return <EntryForm {...props} title={title} entry={entry} from={from} />;
}

function EntryForm(props: { companyId: number; title: string; entry: Entry | null; from: DraftFrom | null; canSubmit: boolean; mayAddMasters: boolean }) {
  const { companyId, entry, from } = props;
  const currency = entry?.currency ?? from?.currency ?? "USD";
  const [boeNo, setBoeNo] = useState(entry?.boe_no ?? "");
  const [boeDate, setBoeDate] = useState(entry?.boe_date ?? "");
  const [port, setPort] = useState(entry?.port_code ?? "");
  const [type, setType] = useState(entry?.boe_type ?? "home");
  const [rate, setRate] = useState(entry?.customs_rate ?? "");
  const [paidBy, setPaidBy] = useState(entry?.paid_by ?? "us");
  const [cha, setCha] = useState(entry?.cha ? String(entry.cha) : "");
  const [challanNo, setChallanNo] = useState(entry?.challan_no ?? "");
  const [challanDate, setChallanDate] = useState(entry?.challan_date ?? "");
  const [notes, setNotes] = useState(entry?.notes ?? "");
  const [lines, setLines] = useState<Draft[]>(() =>
    (entry?.lines ?? from?.lines ?? []).map((l) => ({
      ...l,
      bcd_rate: l.bcd_rate === "0" && !entry ? "" : l.bcd_rate,
      // A saved line keeps its amounts as entered.
      fixed: { assessable: !!entry, bcd: !!entry, sws: !!entry, igst: !!entry },
    })),
  );
  const [again, setAgain] = useState(0);
  const { items: chas, onType: findChas } = useItemSearch<{ id: number; name: string }>(`v1/companies/${companyId}/bills-of-entry/setup/`, [cha], again, (a) => (a as { chas: { id: number; name: string }[] }).chas);
  const [draftId, setDraftId] = useState<number | null>(entry?.id ?? null);
  const [saved, setSaved] = useState(0);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const calc = lines.map((l) => worked(l, rate));
  const duty = r2(calc.reduce((n, c) => n + c.bcd + c.sws + c.other, 0));
  const igst = r2(calc.reduce((n, c) => n + c.igst, 0));
  const change = (i: number, patch: Partial<Draft>) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  const typed = (i: number, key: "assessable" | "bcd" | "sws" | "igst", value: string) =>
    setLines((ls) => ls.map((l, n) => (n === i ? { ...l, [key]: value, fixed: { ...l.fixed, [key]: true } } : l)));
  const reset = (i: number) => change(i, { fixed: { assessable: false, bcd: false, sws: false, igst: false } });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      supplier: entry?.supplier ?? from?.supplier,
      branch: entry?.branch ?? from?.branch,
      boe_no: boeNo,
      boe_date: boeDate || null,
      port_code: port,
      boe_type: type,
      customs_rate: rate || null,
      paid_by: paidBy,
      cha: paidBy === "cha" && cha ? Number(cha) : null,
      challan_no: challanNo,
      challan_date: challanDate || null,
      notes,
      lines: lines.map((l, i) => ({
        receipt_line: l.receipt_line,
        qty: l.qty || "0",
        assessable: l.fixed.assessable ? l.assessable || "0" : null,
        bcd_rate: l.bcd_rate || "0",
        other_duty: l.other_duty || "0",
        igst_rate: l.igst_rate || "0",
        bcd: l.fixed.bcd ? String(calc[i].bcd) : null,
        sws: l.fixed.sws ? String(calc[i].sws) : null,
        igst: l.fixed.igst ? String(calc[i].igst) : null,
      })),
      submit,
    };
    try {
      const done = draftId ? await api<Entry>(`v1/bills-of-entry/${draftId}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/bills-of-entry/`, body);
      announceSaved("bill_of_entry_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSaved((n) => n + 1);
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${kept}`);
      }
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setBusy(false);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  const receipts = [...new Set(lines.map((l) => l.receipt_number))];
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !entry ? "Edit Bill of Entry" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Copy the figures from the customs bill of entry; the duties work themselves out and can be corrected to the paise as assessed."}
        crumbs={[{ label: crumb, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="boe-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy || lines.length === 0}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy || lines.length === 0} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="boe-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <p className="doc-title">{entry?.supplier_name ?? from?.supplier_name}</p>
            <p className="item-sub">
              <b>{entry?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {receipts.map((n) => (
                <span key={n} className="tag">
                  {n}
                </span>
              ))}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Bill of Entry" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Bill of Entry No</span>
                <input value={boeNo} maxLength={20} onChange={(e) => setBoeNo(e.target.value)} />
              </label>
              <label>
                <span className="req">Bill of Entry Date</span>
                <input type="date" value={boeDate} onChange={(e) => setBoeDate(e.target.value)} />
                <span className="small">The entries are dated on it</span>
              </label>
              <label>
                <span className="req">Port Code</span>
                <input value={port} maxLength={10} onChange={(e) => setPort(e.target.value.toUpperCase())} placeholder="e.g. INCCU1" />
              </label>
              <label>
                <span className="req">Type</span>
                <Combobox required value={type} onChange={setType} options={TYPES} ariaLabel="Type" />
                <span className="small">Into-Bond and Ex-Bond come next</span>
              </label>
              <label>
                <span className="req">Customs Exchange Rate</span>
                <input inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} placeholder={`Rupees per ${currency}`} />
                <span className="small">
                  ₹ per {currency} as printed on the bill of entry{from?.receipt_rate ? ` (the receipt was at ${from.receipt_rate})` : ""}. Used only for the assessable value
                </span>
              </label>
              <label>
                <span className="req">Duty Paid By</span>
                <Combobox required value={paidBy} onChange={setPaidBy} options={PAID_BY} ariaLabel="Duty paid by" />
              </label>
              {paidBy === "cha" && (
                <label>
                  <span className="req">CHA</span>
                  <Combobox
                    required
                    value={cha}
                    onChange={setCha}
                    onType={findChas}
                    options={[...chas, ...(entry?.cha && !chas.some((c) => c.id === entry.cha) ? [{ id: entry.cha, name: entry.cha_name }] : [])].map((c) => ({ value: String(c.id), label: c.name }))}
                    create={props.mayAddMasters ? creatable("ledger", `companies/${companyId}/ledgers`, () => setAgain((n) => n + 1)) : undefined}
                    ariaLabel="CHA"
                  />
                  <span className="small">The CHA's ledger is credited with the duty and IGST</span>
                </label>
              )}
              <label>
                Challan No
                <input value={challanNo} maxLength={30} onChange={(e) => setChallanNo(e.target.value)} />
              </label>
              <label>
                Challan Date
                <input type="date" value={challanDate} onChange={(e) => setChallanDate(e.target.value)} />
              </label>
            </div>
          </Fold>
          <Fold title="Items and Duties" open summary={`${lines.length} ${lines.length === 1 ? "line" : "lines"}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th className="num">To Clear</th>
                    <th className="num">Qty</th>
                    <th className="num">Value {currency}</th>
                    <th className="num">Assessable ₹</th>
                    <th className="num">BCD %</th>
                    <th className="num">BCD ₹</th>
                    <th className="num">SWS ₹</th>
                    <th className="num">Other Duty ₹</th>
                    <th className="num">IGST %</th>
                    <th className="num">IGST ₹</th>
                    <th className="no-print" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const c = calc[i];
                    const shown = (key: "assessable" | "bcd" | "sws" | "igst") => (l.fixed[key] ? (l[key] ?? "") : c[key] ? c[key].toFixed(2) : "");
                    return (
                      <tr key={l.receipt_line}>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          <b>{l.item_name}</b>
                          <span className="small">
                            {l.item_number && `${l.item_number} · `}CTH {l.hsn} · {l.receipt_number}
                          </span>
                        </td>
                        <td className="num nowrap">
                          {Number(l.to_clear)} {l.unit_name}
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={l.qty} onChange={(e) => change(i, { qty: e.target.value })} aria-label="Quantity cleared" />
                        </td>
                        <td className="num">{money(String(c.fc))}</td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("assessable")} onChange={(e) => typed(i, "assessable", e.target.value)} aria-label="Assessable value" />
                        </td>
                        <td className="num">
                          <input className="num-in small-in" inputMode="decimal" value={l.bcd_rate} onChange={(e) => change(i, { bcd_rate: e.target.value })} aria-label="BCD %" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("bcd")} onChange={(e) => typed(i, "bcd", e.target.value)} aria-label="BCD amount" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("sws")} onChange={(e) => typed(i, "sws", e.target.value)} aria-label="SWS amount" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={l.other_duty} onChange={(e) => change(i, { other_duty: e.target.value })} aria-label="Other duty" />
                        </td>
                        <td className="num">
                          <input className="num-in small-in" inputMode="decimal" value={l.igst_rate} onChange={(e) => change(i, { igst_rate: e.target.value })} aria-label="IGST %" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("igst")} onChange={(e) => typed(i, "igst", e.target.value)} aria-label="IGST amount" />
                        </td>
                        <td className="no-print nowrap">
                          {(l.fixed.assessable || l.fixed.bcd || l.fixed.sws || l.fixed.igst) && (
                            <button type="button" className="link" onClick={() => reset(i)} title="Work the amounts out again from the rates">
                              Work Out
                            </button>
                          )}{" "}
                          <button type="button" className="link danger" onClick={() => setLines(lines.filter((_, n) => n !== i))}>
                            Remove
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="small">
              "Assessable ₹" starts at the value times the customs rate: add freight and insurance for an FOB order, or correct it to the bill of entry. SWS is 10% of BCD. IGST is on Assessable + BCD + SWS +
              Other Duty. "Other Duty" is anti-dumping, safeguard duty or cess. Type an amount to set it as assessed; "Work Out" goes back to the rates. Lower "Qty" (or remove a line) to clear the rest on
              another bill of entry.
            </p>
          </Fold>
          <Fold title="Totals" open summary={`₹${money(String(r2(duty + igst)))}`}>
            <TotalsTable duty={duty} igst={igst} />
          </Fold>
          {draftId && <LedgerPosting url={`v1/bills-of-entry/${draftId}/ledger-posting/`} stamp={saved} />}
          <Fold title="Notes" open={!!notes}>
            <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} aria-label="Notes" />
          </Fold>
        </div>
        <DocSide type="bill_of_entry" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function EntryView({ companyId, id, can }: { companyId: number; id: number; can: (p: string) => boolean }) {
  const [entry, setEntry] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Entry>(`v1/bills-of-entry/${id}/`).then(setEntry, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("bill_of_entry_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Entry>(`v1/bills-of-entry/${id}/cancel/`, { reason });
      setEntry(done);
      setCancelling(false);
      announceSaved("bill_of_entry_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!entry)
    return (
      <section className="page">
        <PageHeader title="Bill of Entry" crumbs={[{ label: crumb, href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = entry.status === "draft";
  return (
    <section className="page">
      <PageHeader
        title={entry.number ? `Bill of Entry ${entry.number}` : "Bill of Entry (draft)"}
        sub={
          entry.number && entry.submitted_at
            ? `Submitted as ${entry.number} on ${showDate(entry.submitted_at)} at ${new Date(entry.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: crumb, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Edit
              </button>
            )}
            {can("cancel") && entry.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel bill of entry
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Open to Submit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <p className="doc-title">{entry.supplier_name}</p>
            <p className="item-sub">
              <b>{entry.number || "Number given on Submit"}</b>
              <span className={pillClass(entry.status)}>{entry.status_label}</span>
              {entry.receipts.map((r) => (
                <span key={r.id} className="tag">
                  {r.number}
                </span>
              ))}
            </p>
          </div>
          {entry.status === "cancelled" && <p className="use-note">Cancelled: {entry.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this bill of entry cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong customs rate" />
              </label>
              <p className="small">The entries are reversed and the duty comes off the batch cost. Refused once that stock has been used since.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the bill of entry
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel bill of entry
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Bill of Entry" open>
            <dl className="kv">
              {(
                [
                  ["Bill of Entry No", entry.boe_no],
                  ["Bill of Entry Date", showDate(entry.boe_date)],
                  ["Port Code", entry.port_code],
                  ["Type", entry.boe_type_label],
                  ["Customs Exchange Rate", entry.customs_rate ? `₹${Number(entry.customs_rate)} per ${entry.currency}` : ""],
                  ["Duty Paid By", entry.paid_by_label + (entry.cha_name ? ` (${entry.cha_name})` : "")],
                  ["Challan", [entry.challan_no, dmy(entry.challan_date)].filter(Boolean).join(" · ")],
                  ["Branch", entry.branch_name],
                ] as [string, string][]
              )
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
          </Fold>
          <Fold title="Items and Duties" open>
            <DutiesTable lines={entry.lines ?? []} currency={entry.currency} />
          </Fold>
          <Fold title="Totals" open summary={`₹${money(entry.total)}`}>
            <TotalsTable duty={entry.duty_total} igst={entry.igst_total} />
          </Fold>
          <LedgerPosting url={`v1/bills-of-entry/${entry.id}/ledger-posting/`} stamp={entry.status} />
          {entry.notes && (
            <Fold title="Notes" open>
              <p className="pre">{entry.notes}</p>
            </Fold>
          )}
          <Connections companyId={companyId} kind="bill_of_entry" id={entry.id} stamp={entry.status} />
        </div>
        <DocSide type="bill_of_entry" id={entry.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="bill_of_entry" id={entry.id} stamp={JSON.stringify(entry) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
