import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, upload, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { LedgerPosting } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Accounts › TDS Payment (Sidharth, 2026-12-12, preview mockups/tds-payments/1): the month's
 * TDS paid to the government. Each section's "Deducted" comes from its "TDS Payable <section>" ledger,
 * less what earlier TDS payments of the month paid; "Pay Now" is typed. Submit (Owner only) posts
 * Dr TDS Payable per section, Dr "Interest on Late TDS", Cr the bank. The challan (BSR code, date,
 * serial number) is made and paid on the income tax portal and filled in later. Served by
 * buying/tds_payments.py. */

type Line = { id?: number; section: string; shown: string; payment_code: string; amount: string; bsr_code: string; challan_date: string | null; challan_serial: string };
type Payment = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  month: string;
  month_label: string;
  due_date: string;
  pay_date: string;
  paid_from: number;
  paid_from_name: string;
  interest: string;
  total: string;
  narration: string;
  sections: string;
  challan_in: boolean;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  lines?: Line[];
  portal?: { tan: string; major_head: string; minor_head: string };
};
type Due = {
  month: string;
  month_label: string;
  due_date: string;
  sections: { section: string; shown: string; payment_code: string; deducted: string; paid: string; left: string }[];
  tan: string;
  major_head: string;
  minor_head: string;
  banks: { id: number; name: string }[];
};

const base = (companyId: number) => `#/companies/${companyId}/tds-payments`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const lastMonth = () => {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
/** "Print ▾": this page, as the browser prints it. */
const printItems = [{ label: "TDS Payment", onClick: () => window.print() }];

export function TdsPaymentsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.user.is_owner || session.permissions.includes(`accounts.${p}`);
  const owner = session.user.is_owner;
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} owner={owner} />;
  if (view > 0) return <PaymentView companyId={companyId} id={view} can={can} owner={owner} />;
  if (hashParam("challans")) return <ChallansPage companyId={companyId} canCreate={can("create")} owner={owner} />;
  return <PaymentList companyId={companyId} canCreate={can("create")} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "no_challan", label: "Challan Not Filled In" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Payment>[] = [
  { key: "number", label: "Payment No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "month", label: "TDS Of", standard: true, nowrap: true, text: (r) => r.month_label, cell: (r) => r.month_label },
  { key: "date", label: "Pay Date", standard: true, nowrap: true, text: (r) => `${dmy(r.pay_date)} ${showDate(r.pay_date)}`, cell: (r) => dmy(r.pay_date) },
  { key: "sections", label: "Sections", standard: true, text: (r) => r.sections, cell: (r) => r.sections },
  { key: "paid_from", label: "Paid From", standard: true, text: (r) => r.paid_from_name, cell: (r) => r.paid_from_name },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.total} ${money(r.total)}`, cell: (r) => money(r.total) },
  { key: "challan", label: "Challan", standard: true, text: (r) => (r.challan_in ? "Challan In" : "Not filled in"), cell: (r) => (r.challan_in ? <span className="pill on">Challan In</span> : <span className="small">Not filled in</span>) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function PaymentList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("TdsPayments.view", () => listStart("submitted").view);
  const list = useEntryList<Payment>({
    name: "TdsPayments",
    list: "tds-payments",
    url: `v1/companies/${companyId}/tds-payments/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("TdsPayments.selectedId", null);
  useCreated("tds_payment_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `TDS payments: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="TDS Payment"
        crumbs={[{ label: "Entry › Accounts", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "payment" : "payments"}. TDS deducted in a month is paid by the 7th of the next month (30 April for March).`}
        actions={
          <>
            <button type="button" className="secondary" onClick={() => openTab(`${base(companyId)}?challans=1`)}>
              Download Challans
            </button>
            {printing.menu([...printing.items, columns.item])}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New TDS Payment
              </button>
            )}
          </>
        }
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
                    No TDS payments match.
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
          </table>
          <Pager data={list.data} noun="payments" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a payment to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="TDS payment details">
            <SidePanel title={selected.number || "Draft TDS payment"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["TDS Of", selected.month_label],
                  ["Due By", showDate(selected.due_date)],
                  ["Pay Date", showDate(selected.pay_date)],
                  ["Sections", selected.sections],
                  ["Amount", `₹${money(selected.total)}`],
                  ["Paid From", selected.paid_from_name],
                  ["Challan", selected.challan_in ? "Filled in" : "Not filled in"],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="tds_payment" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// What the portal asks -------------------------------------------------------------------------

function PortalBox(props: { tan: string; major: string; minor: string; dueDate: string; lines: { section: string; shown: string; payment_code: string; amount: string }[] }) {
  return (
    <Fold title="For the Income Tax Portal" open>
      <p className="small">
        Make the challan on the income tax portal under "e-Pay Tax" (or the bank's site), then pay it by net banking or NEFT. No system can make or pay the challan for you. Type these:
      </p>
      <dl className="kv">
        {(
          [
            ["TAN", props.tan || "Not set on the company"],
            ["Major Head", props.major],
            ["Minor Head", props.minor],
            ["Due By", showDate(props.dueDate)],
          ] as [string, string][]
        ).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <div className="table-scroll">
        <table className="grid po-lines">
          <thead>
            <tr>
              <th>Section</th>
              <th>Payment Code</th>
              <th className="num">Amount ₹</th>
            </tr>
          </thead>
          <tbody>
            {props.lines.map((l) => (
              <tr key={l.section}>
                <td>{l.shown}</td>
                <td>{l.payment_code || <span className="small">See the portal</span>}</td>
                <td className="num">{money(l.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Fold>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, owner }: { companyId: number; form: string; owner: boolean }) {
  const [p, setP] = useState<Payment | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Payment>(`v1/tds-payments/${Number(form)}/`).then(setP, setError);
  }, [form]);
  const title = form === "new" ? "New TDS Payment" : "Edit TDS Payment";
  const shell = (msg?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Accounts › TDS Payment", href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !p) return shell();
  if (p && p.status !== "draft") return shell("A submitted TDS payment cannot be changed. Cancel it instead.");
  return <PaymentForm companyId={companyId} title={title} p={p} owner={owner} />;
}

function PaymentForm(props: { companyId: number; title: string; p: Payment | null; owner: boolean }) {
  const { companyId, p } = props;
  const [month, setMonth] = useState((p?.month ?? (hashParam("month") || "")).slice(0, 7) || lastMonth());
  const [payDate, setPayDate] = useState(p?.pay_date ?? today());
  const [paidFrom, setPaidFrom] = useState(String(p?.paid_from ?? ""));
  const [interest, setInterest] = useState(p && Number(p.interest) ? p.interest : "");
  const [narration, setNarration] = useState(p?.narration ?? "");
  const [due, setDue] = useState<Due | null>(null);
  const [pay, setPay] = useState<Record<string, string>>(() => Object.fromEntries((p?.lines ?? []).map((l) => [l.section, l.amount])));
  const [ticked, setTicked] = useState<Set<string>>(() => new Set((p?.lines ?? []).map((l) => l.section)));
  const [draftId, setDraftId] = useState<number | null>(p?.id ?? null);
  const [saved, setSaved] = useState(0);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState(!p);

  useEffect(() => {
    if (!month) return;
    api<Due>(`v1/companies/${companyId}/tds-payments/due/?month=${month}-01${draftId ? `&payment=${draftId}` : ""}`).then((d) => {
      setDue(d);
      if (fresh) {
        // A new payment ticks every section with something left, at what is left.
        const left = d.sections.filter((s) => Number(s.left) > 0);
        setTicked(new Set(left.map((s) => s.section)));
        setPay(Object.fromEntries(left.map((s) => [s.section, s.left])));
      }
      if (!paidFrom && d.banks.length === 1) setPaidFrom(String(d.banks[0].id));
    }, setError);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyId, month]);
  const rows = due?.sections ?? [];
  const taken = rows.filter((s) => ticked.has(s.section));
  const sum = taken.reduce((n, s) => n + Number(pay[s.section] || 0), 0);
  const total = sum + Number(interest || 0);
  const tick = (section: string, left: string) => {
    setFresh(false);
    setTicked((t) => {
      const next = new Set(t);
      if (next.has(section)) next.delete(section);
      else {
        next.add(section);
        setPay((v) => ({ ...v, [section]: v[section] || left }));
      }
      return next;
    });
  };
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      month: `${month}-01`,
      pay_date: payDate,
      paid_from: Number(paidFrom) || null,
      interest: interest || "0",
      narration,
      lines: taken.map((s) => ({ section: s.section, amount: pay[s.section] || "0" })),
      submit,
    };
    try {
      const done = draftId ? await api<Payment>(`v1/tds-payments/${draftId}/`, body, "PATCH") : await api<Payment>(`v1/companies/${companyId}/tds-payments/`, body);
      announceSaved("tds_payment_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setFresh(false);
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
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !p ? "Edit TDS Payment" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Pays the TDS deducted in a month to the government."}
        crumbs={[{ label: "Entry › Accounts › TDS Payment", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems} />
            <button type="submit" form="tdsp-form" className={props.owner ? "secondary" : undefined} disabled={busy || taken.length === 0}>
              Save
            </button>
            {props.owner && (
              <button type="button" disabled={busy || taken.length === 0} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="tdsp-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">TDS of {due?.month_label ?? "…"}</p>
            <p className="item-sub">
              <b>{p?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {due && <span className="tag">Due {dmy(due.due_date)}</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Payment" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">TDS Of</span>
                <input
                  type="month"
                  required
                  value={month}
                  onChange={(e) => {
                    setFresh(true);
                    setMonth(e.target.value);
                  }}
                />
                <span className="small">The month the TDS was deducted in.</span>
              </label>
              <label>
                <span className="req">Pay Date</span>
                <input type="date" required value={payDate} onChange={(e) => setPayDate(e.target.value)} />
              </label>
              <label>
                <span className="req">Paid From</span>
                <Combobox required value={paidFrom} onChange={setPaidFrom} options={(due?.banks ?? []).map((b) => ({ value: String(b.id), label: b.name }))} />
              </label>
              <label>
                Interest ₹
                <input type="number" min="0" step="0.01" value={interest} onChange={(e) => setInterest(e.target.value)} placeholder="0.00" />
                <span className="small">For paying late, if any; booked to "Interest on Late TDS".</span>
              </label>
              <label className="wide">
                Narration
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </label>
            </div>
          </Fold>
          <Fold title="Sections" open summary={`₹${money(String(total))}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th className="no-print">Pay</th>
                    <th>Section</th>
                    <th className="num">Deducted ₹</th>
                    <th className="num">Paid Earlier ₹</th>
                    <th className="num">Left ₹</th>
                    <th className="num">Pay Now ₹</th>
                  </tr>
                </thead>
                <tbody>
                  {due && rows.length === 0 && (
                    <tr>
                      <td colSpan={6} className="small">
                        No TDS was deducted in {due.month_label}.
                      </td>
                    </tr>
                  )}
                  {rows.map((s) => (
                    <tr key={s.section} className={ticked.has(s.section) ? undefined : "off"}>
                      <td className="no-print">
                        <input type="checkbox" aria-label={`Pay ${s.section}`} checked={ticked.has(s.section)} onChange={() => tick(s.section, s.left)} />
                      </td>
                      <td>{s.shown}</td>
                      <td className="num">{money(s.deducted)}</td>
                      <td className="num">{money(s.paid)}</td>
                      <td className="num">{money(s.left)}</td>
                      <td className="num">
                        <input
                          className="num"
                          type="number"
                          min="0"
                          step="0.01"
                          aria-label={`Pay now ${s.section}`}
                          disabled={!ticked.has(s.section)}
                          value={ticked.has(s.section) ? (pay[s.section] ?? "") : ""}
                          onChange={(e) => {
                            setFresh(false);
                            setPay((v) => ({ ...v, [s.section]: e.target.value }));
                          }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={5}>Sections</td>
                    <td className="num">{money(String(sum))}</td>
                  </tr>
                  {Number(interest) > 0 && (
                    <tr>
                      <td colSpan={5}>Interest</td>
                      <td className="num">{money(interest)}</td>
                    </tr>
                  )}
                  <tr>
                    <td colSpan={5}>Total</td>
                    <td className="num">{money(String(total))}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
            <p className="small">"Deducted" comes from the "TDS Payable" ledger of each section (bills, debit notes and TDS Adjustments dated in the month), so it always matches the books. Untick a section to leave it out.</p>
          </Fold>
          {due && <PortalBox tan={due.tan} major={due.major_head} minor={due.minor_head} dueDate={due.due_date} lines={taken.map((s) => ({ ...s, amount: pay[s.section] || "0" }))} />}
          {draftId && <LedgerPosting url={`v1/tds-payments/${draftId}/ledger-posting/`} stamp={saved} />}
        </div>
        <DocSide type="tds_payment" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function ChallanTable(props: { p: Payment; editing: boolean; onSaved: (p: Payment) => void; onCancel: () => void }) {
  const { p } = props;
  const lines = p.lines ?? [];
  const [rows, setRows] = useState(() => lines.map((l) => ({ id: l.id ?? 0, bsr_code: l.bsr_code, challan_date: l.challan_date ?? "", challan_serial: l.challan_serial })));
  const [error, setError] = useState<unknown>("");
  const set = (i: number, key: "bsr_code" | "challan_date" | "challan_serial", v: string) => setRows((r) => r.map((x, n) => (n === i ? { ...x, [key]: v } : x)));
  const save = async () => {
    setError("");
    try {
      props.onSaved(await api<Payment>(`v1/tds-payments/${p.id}/challan/`, { lines: rows.map((r) => ({ ...r, challan_date: r.challan_date || null })) }));
    } catch (err) {
      setError(err);
    }
  };
  return (
    <>
      <ErrorNote error={error} />
      <div className="table-scroll">
        <table className="grid po-lines">
          <thead>
            <tr>
              <th>Section</th>
              <th className="num">Paid ₹</th>
              <th>BSR Code</th>
              <th>Challan Date</th>
              <th>Serial No</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={l.id}>
                <td>{l.shown}</td>
                <td className="num">{money(l.amount)}</td>
                {props.editing ? (
                  <>
                    <td>
                      <input aria-label={`BSR code ${l.section}`} inputMode="numeric" maxLength={7} value={rows[i].bsr_code} onChange={(e) => set(i, "bsr_code", e.target.value)} />
                    </td>
                    <td>
                      <input aria-label={`Challan date ${l.section}`} type="date" value={rows[i].challan_date} onChange={(e) => set(i, "challan_date", e.target.value)} />
                    </td>
                    <td>
                      <input aria-label={`Serial number ${l.section}`} inputMode="numeric" maxLength={5} value={rows[i].challan_serial} onChange={(e) => set(i, "challan_serial", e.target.value)} />
                    </td>
                  </>
                ) : (
                  <>
                    <td>{l.bsr_code || <span className="small">Not filled in</span>}</td>
                    <td>{dmy(l.challan_date)}</td>
                    <td>{l.challan_serial}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
          <tfoot>
            {Number(p.interest) > 0 && (
              <tr>
                <td>Interest</td>
                <td className="num">{money(p.interest)}</td>
                <td colSpan={3} />
              </tr>
            )}
            <tr>
              <td>Total</td>
              <td className="num">{money(p.total)}</td>
              <td colSpan={3} />
            </tr>
          </tfoot>
        </table>
      </div>
      {props.editing && (
        <div className="buttons no-print">
          <button type="button" className="link" onClick={props.onCancel}>
            Cancel
          </button>
          <button type="button" onClick={save}>
            Save Challan
          </button>
        </div>
      )}
    </>
  );
}

function PaymentView({ companyId, id, can, owner }: { companyId: number; id: number; can: (p: string) => boolean; owner: boolean }) {
  const [p, setP] = useState<Payment | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [challan, setChallan] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Payment>(`v1/tds-payments/${id}/`).then(setP, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("tds_payment_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Payment>(`v1/tds-payments/${id}/cancel/`, { reason });
      setP(done);
      setCancelling(false);
      announceSaved("tds_payment_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!p)
    return (
      <section className="page">
        <PageHeader title="TDS Payment" crumbs={[{ label: "Entry › Accounts › TDS Payment", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = p.status === "draft";
  const mayCancel = p.status !== "cancelled" && (draft ? can("create") : owner);
  return (
    <section className="page">
      <PageHeader
        title={p.number ? `TDS Payment ${p.number}` : "TDS Payment (draft)"}
        sub={
          p.number && p.submitted_at
            ? `Submitted as ${p.number} on ${showDate(p.submitted_at)} at ${new Date(p.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Accounts › TDS Payment", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${p.id}`)}>
                Edit
              </button>
            )}
            {mayCancel && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel payment
              </button>
            )}
            <ActionsMenu label="Print" items={printItems} />
            {p.status === "submitted" && can("create") && !challan && (
              <button type="button" className={draft ? "link" : undefined} onClick={() => setChallan(true)}>
                {p.challan_in ? "Change Challan" : "Set Challan"}
              </button>
            )}
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${p.id}`)}>
                Open to Submit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">TDS of {p.month_label}</p>
            <p className="item-sub">
              <b>{p.number || "Number given on Submit"}</b>
              <span className={pillClass(p.status)}>{p.status_label}</span>
              {p.status === "submitted" && <span className={p.challan_in ? "pill on" : "tag"}>{p.challan_in ? "Challan In" : "Challan not filled in"}</span>}
            </p>
          </div>
          {p.status === "cancelled" && <p className="use-note">Cancelled: {p.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this TDS payment cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Entered from the wrong bank" />
              </label>
              <p className="small">The entries are reversed and the TDS shows as left to pay again.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the payment
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel payment
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Payment" open>
            <dl className="kv">
              {(
                [
                  ["TDS Of", p.month_label],
                  ["Due By", showDate(p.due_date)],
                  ["Pay Date", showDate(p.pay_date)],
                  ["Paid From", p.paid_from_name],
                  ["Narration", p.narration],
                  ["Made By", p.created_by_name],
                  ["Submitted By", p.submitted_by_name],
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
          <Fold title="Sections and Challans" open summary={`₹${money(p.total)}`}>
            <ChallanTable
              key={`${p.id}-${challan}`}
              p={p}
              editing={challan}
              onSaved={(done) => {
                setP(done);
                setChallan(false);
                announceSaved("tds_payment_saved", { id, name: done.number || "Draft" });
              }}
              onCancel={() => setChallan(false)}
            />
            <p className="small">The challan (BSR code, date and serial number on the bank's receipt) is filled in once it is paid; it posts nothing.</p>
          </Fold>
          {p.portal && p.status !== "cancelled" && <PortalBox tan={p.portal.tan} major={p.portal.major_head} minor={p.portal.minor_head} dueDate={p.due_date} lines={p.lines ?? []} />}
          <LedgerPosting url={`v1/tds-payments/${p.id}/ledger-posting/`} stamp={p.status} />
          <Connections companyId={companyId} kind="tds_payment" id={p.id} stamp={p.status} />
        </div>
        <DocSide type="tds_payment" id={p.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="tds_payment" id={p.id} stamp={JSON.stringify(p) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}

// Download Challans ---------------------------------------------------------------------------

type Challan = {
  id: number;
  bsr_code: string;
  challan_date: string;
  challan_serial: string;
  cin: string;
  amount: string;
  major_head: string;
  minor_head: string;
  section: string;
  payment: number | null;
  payment_number: string;
  month: string;
};
type ChallanList = { tan: string; sandbox: boolean; mobile: string; from: string; to: string; challans: Challan[] };
type TakenIn = { read: number; new: number; matched: number; unread: string[] };

const monthsAgo = (n: number) => {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - n);
  return d.toISOString().slice(0, 10);
};

/** Entry › Accounts › TDS Payment › "Download Challans" (preview mockups/tds-payments/1 part B): the
 * challans the government holds for the TAN, from a CSI file downloaded through Sandbox with an OTP
 * to the TAN's registered mobile, or uploaded; matched to TDS payments (buying/tds_challans.py). */
function ChallansPage({ companyId, canCreate, owner }: { companyId: number; canCreate: boolean; owner: boolean }) {
  const [from, setFrom] = useKept("TdsChallans.from", () => monthsAgo(3));
  const [to, setTo] = useKept("TdsChallans.to", () => today());
  const [list, setList] = useState<ChallanList | null>(null);
  const [mobile, setMobile] = useState("");
  const [reference, setReference] = useState("");
  const [otp, setOtp] = useState("");
  const [note, setNote] = useState("");
  const [result, setResult] = useState<TakenIn | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const chooser = useRef<HTMLInputElement>(null);
  const reload = useCallback(() => {
    api<ChallanList>(`v1/companies/${companyId}/tds-challans/?from=${from}&to=${to}`).then((l) => {
      setList(l);
      setMobile((m) => m || l.mobile);
    }, setError);
  }, [companyId, from, to]);
  useEffect(reload, [reload]);
  const run = async (work: () => Promise<void>) => {
    setError("");
    setBusy(true);
    try {
      await work();
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const askOtp = () =>
    run(async () => {
      const got = await api<{ reference_id: string; message: string }>(`v1/companies/${companyId}/tds-challans/otp/`, { date_from: from, date_to: to, mobile });
      setReference(got.reference_id);
      setOtp("");
      setNote(`An OTP was sent to ${mobile}. ${got.message}`.trim());
    });
  const verify = () =>
    run(async () => {
      const got = await api<TakenIn>(`v1/companies/${companyId}/tds-challans/verify/`, { reference_id: reference, otp });
      setReference("");
      setNote("");
      setResult(got);
      reload();
    });
  const pickFile = (file: File | undefined) =>
    file &&
    run(async () => {
      const form = new FormData();
      form.append("file", file);
      setResult(await upload<TakenIn>(`v1/companies/${companyId}/tds-challans/upload/`, form));
      reload();
    });
  const unmatch = (c: Challan) =>
    run(async () => {
      await api(`v1/tds-challans/${c.id}/unmatch/`, {});
      reload();
    });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const rows = list?.challans ?? [];
  return (
    <section className="page">
      <PageHeader
        title="Download Challans"
        crumbs={[{ label: "Entry › Accounts › TDS Payment", href: base(companyId) }]}
        sub={`The challans paid for TAN ${list?.tan || "…"}, as the government has them, matched to the TDS payments in the books.`}
        actions={
          <button type="button" className="link" onClick={close}>
            Close
          </button>
        }
      />
      <ErrorNote error={error} />
      {list && !list.tan && <p className="use-note">Set the company's TAN first (Admin › Companies).</p>}
      {canCreate && list?.tan && (
        <Fold title="Bring In Challans" open>
          <div className="item-fields">
            <label>
              <span className="req">Deposited From</span>
              <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
            </label>
            <label>
              <span className="req">To</span>
              <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
            </label>
            {list.sandbox && (
              <label>
                <span className="req">Mobile Registered for the TAN</span>
                <input inputMode="numeric" maxLength={10} value={mobile} onChange={(e) => setMobile(e.target.value.replace(/\D/g, ""))} placeholder="10 digits" />
              </label>
            )}
            {reference && (
              <label>
                <span className="req">OTP</span>
                <input autoFocus inputMode="numeric" maxLength={8} value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))} />
              </label>
            )}
          </div>
          {note && <p className="small">{note}</p>}
          <div className="buttons">
            <input
              ref={chooser}
              className="sr-only"
              type="file"
              accept=".csi,.txt,text/plain"
              onChange={(e) => {
                pickFile(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <button type="button" className="secondary" disabled={busy} onClick={() => chooser.current?.click()}>
              Upload CSI File
            </button>
            {list.sandbox &&
              (reference ? (
                <button type="button" disabled={busy || otp.length < 4} onClick={verify}>
                  Download
                </button>
              ) : (
                <button type="button" disabled={busy || mobile.length !== 10} onClick={askOtp}>
                  Send OTP
                </button>
              ))}
          </div>
          <p className="small">
            {list.sandbox ? '"Send OTP" has an OTP sent to the mobile registered for the TAN; type it and click "Download". ' : ""}
            Or download the challan status (CSI) file yourself from the bank or the TIN site and click "Upload CSI File". A challan already brought in is never added twice.
          </p>
          {result && (
            <p className="use-note">
              {result.read} challans read, {result.new} new, {result.matched} matched to TDS payments.
              {result.unread.length > 0 && ` ${result.unread.length} lines could not be read: ${result.unread.join(" | ")}`}
            </p>
          )}
        </Fold>
      )}
      <Fold title="Challans" open summary={`${rows.length} · ₹${money(String(rows.reduce((n, c) => n + Number(c.amount), 0)))}`}>
        <div className="table-scroll">
          <table className="grid po-lines">
            <thead>
              <tr>
                <th>BSR Code</th>
                <th>Challan Date</th>
                <th>Serial No</th>
                <th>Heads</th>
                <th className="num">Amount ₹</th>
                <th>Matched To</th>
              </tr>
            </thead>
            <tbody>
              {list && rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="small">
                    No challans brought in for these dates yet.
                  </td>
                </tr>
              )}
              {rows.map((c) => (
                <tr key={c.id}>
                  <td>{c.bsr_code}</td>
                  <td className="nowrap">{dmy(c.challan_date)}</td>
                  <td>{c.challan_serial}</td>
                  <td>{[c.major_head, c.minor_head].filter(Boolean).join(" / ")}</td>
                  <td className="num">{money(c.amount)}</td>
                  <td>
                    {c.payment ? (
                      <>
                        <a href={`${base(companyId)}?view=${c.payment}`}>{c.payment_number}</a> {c.section} ✓
                        {owner && (
                          <button type="button" className="link" onClick={() => unmatch(c)}>
                            Unmatch
                          </button>
                        )}
                      </>
                    ) : (
                      <>
                        <span className="small">Not in books</span>{" "}
                        {canCreate && (
                          <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=new&month=${c.month.slice(0, 10)}`)}>
                            Make TDS Payment
                          </button>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small">
          A challan matches a submitted TDS Payment section without a challan, of the same amount (or the payment's only section with its interest), paid within 10 days of the deposit date; the
          section then gets the challan's BSR code, date and serial number. A challan with nothing to match is "Not in books".
        </p>
      </Fold>
    </section>
  );
}
