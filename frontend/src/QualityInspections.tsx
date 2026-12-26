import { useCallback, useEffect, useState } from "react";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { BatchLink } from "./BatchLink";
import { Field, Fields, FieldTicks, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Quality › Quality Inspection (Sidharth, 2026-12-12, preview 3 in
 * mockups/quality-receiving): a submitted Goods Receipt makes one draft per batch of an item whose
 * "Quality check on receipt" is ticked; the batch waits in Quarantine. The Quality role opens the
 * packages shown, answers the item's check list and passes or rejects the whole batch: Pass
 * releases it for picking and issue, Reject holds it for good and tells Purchase. No stock or
 * ledger entry. */

/** One check as the server sends it, on a receipt (Receipt Checks) or an inspection. */
export type CheckRow = {
  position: number;
  name: string;
  kind: "pass_fail" | "reading" | "choice" | "document";
  description: string;
  min_value: string | null;
  max_value: string | null;
  unit: string;
  choices: string[];
  must_pass: boolean;
  photo: boolean;
  passed: boolean | null;
  reading: string;
  answer: string;
  note: string;
  source?: string;
  each_package?: boolean;
  readings?: Record<string, string>;
};
/** What the form sends back for one check. */
export type CheckAnswer = { position: number; reading: string; answer: string; note: string; readings: Record<string, string> };

type Package = { id: number; number: string; qty: string };
type Inspection = {
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  inspection_date: string;
  receipt: number;
  receipt_number: string;
  receipt_date: string;
  supplier_name: string;
  branch_name: string;
  item: number;
  item_name: string;
  item_number: string;
  unit_name: string;
  batch: number | null;
  batch_number: string;
  batch_status_label: string;
  qty: string;
  package_count: number;
  check_list_name: string;
  checked_by_role_name: string;
  result: "" | "pass" | "some" | "reject";
  result_label: string;
  remarks: string;
  released_anyway: boolean;
  anyway_reason: string;
  cancel_reason: string;
  submitted_at: string | null;
  submitted_by_name: string;
  created_by_name: string;
  failed_count?: number;
  sample?: number[];
  rejected?: number[];
  failed_bags?: number[];
  purchase_returns?: { id: number; number: string; status_label: string }[];
  packages?: Package[];
  checks?: CheckRow[];
  receipt_checks?: { name: string; passed: boolean | null; note: string }[];
};

const VIEWS: [string, string][] = [
  ["draft", "Waiting"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
  ["all", "All"],
];
const RESULTS = [
  { value: "pass", label: "Pass Whole Batch" },
  { value: "some", label: "Pass, Reject Some Bags" },
  { value: "reject", label: "Reject Whole Batch" },
];
export const inspectionsBase = (companyId: number) => `#/companies/${companyId}/quality-inspections`;
const CRUMB = "Entry › Quality › Quality Inspection";
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pdf = (id: number, download = false) => openTab(`${API_ROOT}/v1/quality-inspections/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number) => [
  { label: "Inspection Report", onClick: () => pdf(id) },
  { label: "Download PDF", onClick: () => pdf(id, true) },
];
const can = (session: SignedIn, action: string) => session.user.is_owner || session.permissions.includes(`quality.${action}`);
const num = (v: string | null) => (v === null || v === "" ? "" : String(Number(v)));
const pillOf = (q: Inspection) =>
  q.status === "draft" ? "pill warn" : q.status === "cancelled" ? "pill" : q.result === "reject" ? "pill bad" : q.result === "some" ? "pill warn" : "pill on";
const stateOf = (q: Inspection) => (q.status === "draft" ? "Waiting" : q.status === "cancelled" ? "Cancelled" : q.result === "reject" ? "Rejected" : q.result === "some" ? "Part Rejected" : q.released_anyway ? "Released Anyway" : "Passed");

/** "Max 7 %", "Good · Fair · Poor", "File attached". */
export function limitsText(c: CheckRow): string {
  if (c.kind === "reading") {
    const parts = [c.min_value !== null ? `Min ${num(c.min_value)}` : "", c.max_value !== null ? `Max ${num(c.max_value)}` : ""];
    return [parts.filter(Boolean).join(" · "), c.unit].filter(Boolean).join(" ");
  }
  if (c.kind === "choice") return c.choices.join(" · ");
  if (c.kind === "pass_fail") return "Pass or Fail";
  return "File attached";
}

/** Whether one answer passes, as the server judges it (shown while typing). */
function judge(c: CheckRow, value: string): boolean | null {
  if (value === "") return null;
  if (c.kind === "reading") {
    const n = Number(value);
    if (Number.isNaN(n)) return null;
    return (c.min_value === null || n >= Number(c.min_value)) && (c.max_value === null || n <= Number(c.max_value));
  }
  if (c.kind === "choice") return c.choices.length ? value === c.choices[0] : null;
  if (c.kind === "pass_fail") return value === "pass" ? true : value === "fail" ? false : null;
  return null;
}

export const answersOf = (checks: CheckRow[]): CheckAnswer[] =>
  checks.map((c) => ({ position: c.position, reading: c.reading ?? "", answer: c.answer ?? "", note: c.note ?? "", readings: { ...(c.readings ?? {}) } }));

function Verdict({ passed }: { passed: boolean | null }) {
  if (passed === null) return <span className="pill warn">Not Done</span>;
  return passed ? <span className="pill on">Pass</span> : <span className="pill bad">Fail</span>;
}

/** One answer box for a check: a number, a pick or Pass/Fail. */
function AnswerBox({ c, value, onChange, label }: { c: CheckRow; value: string; onChange: (v: string) => void; label: string }) {
  if (c.kind === "reading") return <input className="num" inputMode="decimal" aria-label={label} style={{ width: 90 }} value={value} onChange={(ev) => onChange(ev.target.value)} />;
  if (c.kind === "choice")
    return <Combobox value={value} onChange={onChange} ariaLabel={label} empty="Not checked" options={c.choices.map((x) => ({ value: x, label: x }))} />;
  if (c.kind === "pass_fail")
    return (
      <Combobox
        value={value}
        onChange={onChange}
        ariaLabel={label}
        empty="Not checked"
        options={[
          { value: "pass", label: "Pass" },
          { value: "fail", label: "Fail" },
        ]}
      />
    );
  return <span className="small">Add the file in Attachments</span>;
}

const shownAnswer = (c: CheckRow, value: string) => (c.kind === "pass_fail" ? (value === "pass" ? "Pass" : value === "fail" ? "Fail" : "") : c.kind === "reading" && value ? `${num(value)} ${c.unit}`.trim() : value);

/**
 * The checks table, on the Goods Receipt (Receipt Checks) and the inspection. `answers` set means
 * it can be filled in; `sample` gives a check marked "Each Package" one answer per package opened.
 */
export function ChecksTable(props: {
  checks: CheckRow[];
  answers?: CheckAnswer[];
  onChange?: (a: CheckAnswer[]) => void;
  sample?: Package[];
}) {
  const { checks, answers, onChange } = props;
  const sample = props.sample ?? [];
  const answerOf = (c: CheckRow) => answers?.find((a) => a.position === c.position);
  const set = (position: number, patch: Partial<CheckAnswer>) => onChange?.((answers ?? []).map((a) => (a.position === position ? { ...a, ...patch } : a)));
  const passedOf = (c: CheckRow): boolean | null => {
    const a = answerOf(c);
    if (!a || c.kind === "document") return c.passed;
    if (c.each_package) {
      const results = sample.map((p) => judge(c, a.readings[String(p.id)] ?? ""));
      if (!results.length || results.some((r) => r === null)) return null;
      return results.every(Boolean);
    }
    return judge(c, c.kind === "reading" ? a.reading : a.answer);
  };
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th style={{ minWidth: 200 }}>Check</th>
            <th>Limits</th>
            <th style={{ minWidth: 180 }}>Answer</th>
            <th>Result</th>
            <th style={{ minWidth: 160 }}>Note</th>
          </tr>
        </thead>
        <tbody>
          {checks.map((c) => {
            const a = answerOf(c);
            const value = c.kind === "reading" ? (a?.reading ?? c.reading) : (a?.answer ?? c.answer);
            return (
              <tr key={c.position} id={`qc-check-${c.position}`}>
                <td>{c.position}</td>
                <td>
                  <b>{c.name}</b>
                  {c.description && <div className="small">{c.description}</div>}
                  <div className="small">
                    {[c.must_pass && "Must Pass", c.each_package && "Each Package", c.photo && "Photo", c.source && c.source !== "Item" && c.source !== "Item Group" && c.source].filter(Boolean).join(" · ")}
                  </div>
                </td>
                <td className="small">{limitsText(c)}</td>
                <td>
                  {c.each_package ? (
                    sample.length ? (
                      <div style={{ display: "grid", gridTemplateColumns: "auto auto", gap: "4px 8px", alignItems: "center" }}>
                        {sample.map((p) => {
                          const v = (a ?? { readings: c.readings ?? {} }).readings[String(p.id)] ?? "";
                          const ok = judge(c, v);
                          return [
                            <span key={`n${p.id}`} className={`small${ok === false ? " error" : ""}`}>
                              {p.number}
                            </span>,
                            a && onChange ? (
                              <AnswerBox key={`v${p.id}`} c={c} label={`${c.name} for ${p.number}`} value={v} onChange={(x) => set(c.position, { readings: { ...a.readings, [String(p.id)]: x } })} />
                            ) : (
                              <span key={`v${p.id}`}>{shownAnswer(c, v)}</span>
                            ),
                          ];
                        })}
                      </div>
                    ) : (
                      <span className="small">Pick the packages to open first</span>
                    )
                  ) : a && onChange ? (
                    <AnswerBox c={c} label={c.name} value={value} onChange={(x) => set(c.position, c.kind === "reading" ? { reading: x } : { answer: x })} />
                  ) : (
                    shownAnswer(c, value)
                  )}
                </td>
                <td>
                  <Verdict passed={passedOf(c)} />
                </td>
                <td>{a && onChange ? <input value={a.note} maxLength={200} aria-label={`Note on ${c.name}`} onChange={(ev) => set(c.position, { note: ev.target.value })} /> : c.note}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function QualityInspectionsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <InspectionView companyId={companyId} id={view} session={session} />;
  return <InspectionList companyId={companyId} />;
}

const COLUMNS: Column<Inspection>[] = [
  { key: "number", label: "Inspection No", fixed: true, text: (q) => q.number || "Draft", cell: (q) => <b>{q.number || "Draft"}</b> },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (q) => shortDate(q.inspection_date), cell: (q) => shortDate(q.inspection_date) },
  { key: "receipt", label: "Goods Receipt", standard: true, text: (q) => q.receipt_number, cell: (q) => q.receipt_number },
  { key: "supplier", label: "Supplier", standard: true, text: (q) => q.supplier_name, cell: (q) => q.supplier_name },
  { key: "item", label: "Item", standard: true, text: (q) => q.item_name, cell: (q) => q.item_name },
  { key: "batch", label: "Batch", standard: true, text: (q) => q.batch_number, cell: (q) => q.batch_number },
  { key: "qty", label: "Qty", standard: true, num: true, sort: false, text: (q) => `${num(q.qty)} ${q.unit_name}`, cell: (q) => `${num(q.qty)} ${q.unit_name}` },
  { key: "result", label: "Result", standard: true, text: (q) => q.result_label, cell: (q) => q.result_label },
  { key: "status", label: "Status", standard: true, text: stateOf, cell: (q) => <span className={pillOf(q)}>{stateOf(q)}</span> },
];

function InspectionList({ companyId }: { companyId: number }) {
  const [view, setView] = useKept("QualityInspections.view", hashParam("status") ?? "draft");
  const list = useEntryList<Inspection>({
    name: "QualityInspections",
    list: "quality-inspections",
    url: `v1/companies/${companyId}/quality-inspections/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("QualityInspections.selectedId", null);
  useCreated("quality_inspection_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Quality inspections: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`, scope: "", load: list.load });
  const open = (id: number) => openTab(`${inspectionsBase(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Quality Inspection"
        crumbs={[{ label: "Entry › Quality", href: inspectionsBase(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "inspection" : "inspections"} · batches held in Quarantine until passed`}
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
                options={VIEWS.map(([value, label]) => ({ value, label }))}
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
                    {view === "draft" ? "Nothing is waiting for a quality check." : "No inspections match."}
                  </td>
                </tr>
              )}
              {shown.map((q) => (
                <tr
                  key={q.id}
                  tabIndex={0}
                  className={selected?.id === q.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === q.id ? null : q.id)}
                  onDoubleClick={() => open(q.id)}
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter") open(q.id);
                  }}
                >
                  <Cells shown={columns.shown} row={q} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="inspections" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click an inspection to see it at the right; double-click or press Enter to open it. The "Waiting" view shows the oldest first.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Inspection details">
            <SidePanel title={selected.number || "Draft"} tag={stateOf(selected)}>
              <SideRows
                rows={[
                  ["Goods Receipt", selected.receipt_number],
                  ["Item", selected.item_name],
                  ["Batch", selected.batch_number],
                  ["Qty", `${num(selected.qty)} ${selected.unit_name} in ${selected.package_count} packages`],
                  ["Failed Checks", selected.failed_count ? String(selected.failed_count) : ""],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="quality_inspection" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One inspection --------------------------------------------------------------------

function InspectionView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const base = inspectionsBase(companyId);
  const [q, setQ] = useState<Inspection | null>(null);
  const [error, setError] = useState<unknown>("");
  const [date, setDate] = useState("");
  const [sample, setSample] = useState<number[]>([]);
  const [answers, setAnswers] = useState<CheckAnswer[]>([]);
  const [result, setResult] = useState("");
  const [rejected, setRejected] = useState<number[]>([]);
  const [remarks, setRemarks] = useState("");
  const [anyway, setAnyway] = useState(false);
  const [anywayReason, setAnywayReason] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [busy, setBusy] = useState(false);
  const take = useCallback((x: Inspection) => {
    setQ(x);
    setDate(x.inspection_date);
    setSample(x.sample ?? []);
    setAnswers(answersOf(x.checks ?? []));
    setResult(x.result);
    setRejected(x.rejected ?? []);
    setRemarks(x.remarks);
    setAnyway(x.released_anyway);
    setAnywayReason(x.anyway_reason);
  }, []);
  useEffect(() => {
    api<Inspection>(`v1/quality-inspections/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  const drafts = useSavedDrafts(companyId, "quality_inspection", q?.status === "submitted" ? q.id : null, q);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Inspection) => {
    take(x);
    setCancelling(false);
    announceSaved("quality_inspection_saved", { id: x.id, name: x.number || "Draft" });
  };
  const save = async (submit: boolean) => {
    if (!q) return;
    setError("");
    setBusy(true);
    try {
      done(
        await api<Inspection>(
          `v1/quality-inspections/${q.id}/`,
          { inspection_date: date, sample, checks: answers, result, rejected: result === "some" ? rejected : [], remarks, released_anyway: anyway, anyway_reason: anywayReason, submit },
          "PATCH",
        ),
      );
    } catch (err) {
      setError(err);
      // A refused Submit leaves the draft as it was saved before: read it again.
      if (submit) api<Inspection>(`v1/quality-inspections/${q.id}/`).then(take, () => undefined);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!q) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Inspection>(`v1/quality-inspections/${q.id}/cancel/`, { reason }));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  if (!q)
    return (
      <section className="page">
        <PageHeader title="Quality Inspection" crumbs={[{ label: CRUMB, href: base }]} />
        <ErrorNote error={error} />
      </section>
    );
  const mayEdit = q.status === "draft" && can(session, "create");
  const owner = session.user.is_owner;
  const packages = q.packages ?? [];
  const opened = packages.filter((p) => sample.includes(p.id));
  const checks = q.checks ?? [];
  const failedMust = checks.filter((c) => c.must_pass && c.passed === false).map((c) => c.name);
  const unit = q.unit_name;
  const kept = packages.filter((p) => !rejected.includes(p.id));
  const out = packages.filter((p) => rejected.includes(p.id));
  const sum = (ps: Package[]) => num(String(ps.reduce((t, p) => t + Number(p.qty), 0)));
  const title = q.number ? `Quality Inspection ${q.number}` : "Quality Inspection (Waiting)";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={q.submitted_at ? `Submitted as ${q.number} on ${at(q.submitted_at)} by ${q.submitted_by_name}` : `${q.item_name} · ${num(q.qty)} ${q.unit_name} in ${q.package_count} packages · from ${q.receipt_number}`}
        crumbs={[{ label: CRUMB, href: base }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {q.status !== "cancelled" && owner && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(q.id)} />
            {q.status === "submitted" && q.result !== "pass" && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  draftOr(companyId, drafts, "purchase_return", {
                    label: "Purchase Return (rejected goods)",
                    onClick: () => openTab(`#/companies/${companyId}/purchase-returns?form=new&receipt=${q.receipt}`),
                  }),
                ]}
              />
            )}
            {mayEdit && (
              <button type="button" className="link" disabled={busy} onClick={() => save(false)}>
                Save
              </button>
            )}
            {mayEdit && can(session, "submit") && (
              <button type="button" disabled={busy} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">
              {q.item_name}
              {q.batch_number ? ` · Batch ${q.batch_number}` : ""}
            </p>
            <p className="item-sub">
              {q.number && <b>{q.number}</b>}
              <span className={pillOf(q)}>{stateOf(q)}</span>
            </p>
          </div>
          {q.status === "cancelled" && <p className="use-note">Cancelled: {q.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this inspection cancelled?</b>
                <input autoFocus value={reason} onChange={(ev) => setReason(ev.target.value)} placeholder="e.g. Wrong result given" />
              </label>
              <p className="small">The batch goes back to Quarantine until it is checked again.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel Inspection
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="What Came In" open summary={`${q.receipt_number} · ${q.supplier_name}`}>
            <Fields>
              <Field name="Receipt" hint="The Goods Receipt">
                <span className="lf-read">
                  <a href={`#/companies/${companyId}/goods-receipts?view=${q.receipt}`}>{q.receipt_number}</a>
                </span>
              </Field>
              <Field name="Supplier">
                <span className="lf-read">{q.supplier_name}</span>
              </Field>
              <Field name="Item">
                <span className="lf-read">
                  {q.item_name} <span className="small">{q.item_number}</span>
                </span>
              </Field>
              <Field name="Batch" note={q.batch && <span className="small">Now: {q.batch_status_label}</span>}>
                <span className="lf-read">{q.batch ? <BatchLink id={q.batch} number={q.batch_number} /> : "Not batch-tracked"}</span>
              </Field>
              <Field name="Qty">
                <span className="lf-read">
                  {num(q.qty)} {q.unit_name} in {q.package_count} packages
                </span>
              </Field>
              <Field name="Check List">
                <span className="lf-read">{q.check_list_name}</span>
              </Field>
              <Field name="Checked By">
                <span className="lf-read">{q.checked_by_role_name || "Quality"}</span>
              </Field>
              <Field name="QC Date" required={mayEdit} hint="The inspection date">
                {mayEdit ? <input type="date" required value={date} min={q.receipt_date} onChange={(ev) => setDate(ev.target.value)} /> : <span className="lf-read">{shortDate(q.inspection_date)}</span>}
              </Field>
            </Fields>
          </Fold>
          {packages.length > 0 && (
            <Fold title="Packages To Open" open summary={`${opened.length} of ${packages.length} packages`}>
              <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
                {packages.map((p) => {
                  const on = sample.includes(p.id);
                  return mayEdit ? (
                    <button key={p.id} type="button" className={on ? "" : "link"} title={`${num(p.qty)} ${q.unit_name}`} onClick={() => setSample(on ? sample.filter((x) => x !== p.id) : [...sample, p.id])}>
                      {p.number}
                    </button>
                  ) : (
                    <span key={p.id} className={on ? "pill on" : "pill"}>
                      {p.number}
                    </span>
                  );
                })}
              </div>
              <p className="small">The packages picked here (spread over the batch) are opened and sampled. Click a package to add or take it off; Save to keep the change.</p>
            </Fold>
          )}
          {(q.receipt_checks ?? []).length > 0 && (
            <Fold title="Receipt Checks (on the Goods Receipt)" summary={`${(q.receipt_checks ?? []).filter((c) => c.passed === false).length} failed`}>
              <table className="grid">
                <tbody>
                  {(q.receipt_checks ?? []).map((c) => (
                    <tr key={c.name}>
                      <td>{c.name}</td>
                      <td>
                        <Verdict passed={c.passed} />
                      </td>
                      <td className="small">{c.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          <Fold title="Checks" open summary={`${checks.filter((c) => c.passed === false).length} failed · ${checks.filter((c) => c.passed === null).length} not done`}>
            <ChecksTable checks={checks} answers={mayEdit ? answers : undefined} onChange={mayEdit ? setAnswers : undefined} sample={opened} />
            {mayEdit && <p className="small">Results show as you type; Save to keep them. A "Document" check passes once its file is in Attachments (here or on the Goods Receipt).</p>}
          </Fold>
          <Fold title="Result" open summary={q.result_label || "Not given"}>
            {mayEdit ? (
              <Fields>
                <Field name="Result" required hint="Pass releases the batch for picking and issue; rejected goods are held, Purchase is told and a draft Purchase Return is made.">
                  <Combobox
                    value={result}
                    onChange={(v) => {
                      setResult(v);
                      // Start from the bags that failed a check made on each package.
                      if (v === "some" && !rejected.length) setRejected(q.failed_bags ?? []);
                    }}
                    empty="Not given"
                    options={RESULTS.filter((r) => r.value !== "some" || (q.batch && packages.length > 1))}
                  />
                </Field>
                <Field name="Remarks" span={2}>
                  <input value={remarks} maxLength={300} onChange={(ev) => setRemarks(ev.target.value)} />
                </Field>
                {result === "some" && (
                  <div className="lf-span3">
                    <b>Bags Rejected</b>
                    <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 6 }}>
                      {packages.map((p) => {
                        const on = rejected.includes(p.id);
                        return (
                          <button key={p.id} type="button" className={on ? "link danger" : "link"} title={`${num(p.qty)} ${unit}`} onClick={() => setRejected(on ? rejected.filter((x) => x !== p.id) : [...rejected, p.id])}>
                            {on ? "✕ " : ""}
                            {p.number}
                          </button>
                        );
                      })}
                    </div>
                    <p className="small">
                      Filled from the bags that failed; click a bag to add or take it off. Released: {kept.length} bags · {sum(kept)} {unit}. Rejected (held, not usable): {out.length} bags · {sum(out)} {unit}.
                    </p>
                  </div>
                )}
                {owner && (result === "pass" || result === "some") && failedMust.length > 0 && (
                  <>
                    <FieldTicks name="Override" span={3} hint={`Owner only: a must-pass check failed (${failedMust.join(", ")})`}>
                      <label className="check">
                        <input type="checkbox" checked={anyway} onChange={(ev) => setAnyway(ev.target.checked)} />
                        Release Anyway
                      </label>
                    </FieldTicks>
                    {anyway && (
                      <Field name="Reason" required span={3}>
                        <input value={anywayReason} maxLength={200} onChange={(ev) => setAnywayReason(ev.target.value)} />
                      </Field>
                    )}
                  </>
                )}
              </Fields>
            ) : (
              <dl className="kv">
                {[
                  ["Result", q.result_label],
                  ["Remarks", q.remarks],
                  ["Bags Rejected", out.length ? `${out.map((p) => p.number).join(", ")} (${sum(out)} ${unit}, held)` : ""],
                  ["Released Anyway", q.released_anyway ? `Yes: ${q.anyway_reason}` : ""],
                ]
                  .filter(([, v]) => v)
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
              </dl>
            )}
          </Fold>
          {!!q.purchase_returns?.length && (
            <Fold title="Sent Back" open summary={`${q.purchase_returns.length} purchase return`}>
              <ul>
                {q.purchase_returns.map((r) => (
                  <li key={r.id}>
                    <a href={`#/companies/${companyId}/purchase-returns?view=${r.id}`}>{r.number || "Draft Purchase Return"}</a> · {r.status_label}
                  </li>
                ))}
              </ul>
              <p className="small">Made by Submit with the rejected goods, reason "Quality rejected"; Purchase checks and submits it.</p>
            </Fold>
          )}
          <Connections companyId={companyId} kind="quality_inspection" id={q.id} stamp={q.status} />
        </div>
        <DocSide type="quality_inspection" id={q.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Details">
            <SideRows
              rows={[
                ["Branch", q.branch_name],
                ["Made By", q.created_by_name],
                ["Submitted By", q.submitted_by_name],
              ]}
            />
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="quality_inspection" id={q.id} stamp={JSON.stringify(q) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
