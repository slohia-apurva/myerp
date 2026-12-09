import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type PrintSheet } from "./Exchange";
import { groupPaths, useItemGroups } from "./ItemGroups";
import { useKept } from "./Keep";
import { Fold, openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { useScheduleEmail } from "./ReportSchedules";

/** Reports › Stock › Item Setup Check (Sidharth, 2026-12-08, previews
 * mockups/item-setup-check/1-2): items whose setup is not complete, so that planning, draft
 * orders, posting or GST cannot run on their own. Red marks stop or skip the automatic step;
 * amber ones let it run with a guess. An Owner can mark a check "Not Needed" for an item. */

type Fix = { kind: "item"; section: string } | { kind: "group"; id: number } | { kind: "party"; id: number } | { kind: "bom" };
type Mark = { code: string; label: string; area: string; amber: boolean; skipped: boolean; reason: string; fix: Fix };
type Row = {
  id: number;
  item_number: string;
  name: string;
  group: string;
  fulfilment: string;
  fulfilment_code: string;
  marks: Mark[];
  count: number;
};
type Check = { code: string; area: string; area_label: string; label: string; applies: string; stops: string; amber: boolean };
type Data = Paged<Row> & {
  company_name: string;
  items: string;
  branches: { id: number; name: string }[];
  branch_name: string;
  checks: Check[];
  areas: { key: string; label: string }[];
  tiles: { checked: number; complete: number; areas: Record<string, number> };
  may_skip: boolean;
};

const ITEMS = [
  { value: "in_use", label: "In Use", hint: "stock, or entries in the last 12 months" },
  { value: "all", label: "All Active Items" },
];
const FULFILMENTS = [
  { value: "none", label: "Not Set" },
  { value: "purchase", label: "Purchase" },
  { value: "purchase_customer", label: "Purchase for Customer (Bill and Hold)" },
  { value: "manufacture", label: "Manufacture" },
  { value: "customer_provided", label: "Customer Provided" },
];
const AREA_NOTES: Record<string, string> = {
  planning: "fulfilment, stock planning, supplier, lead time, rate",
  manufacturing: "no default BOM, no best before",
  customer: "no customer, Bill and Hold twin",
  ledgers: "item group ledgers in this company",
  gst: "no GST rate, no delivery HSN",
};

/** Where a mark is put right: the item form at its section, the item's main group, the
 * company's ledgers (a supplier ledger), or a new BOM for the item. */
function fixHref(row: Row, mark: Mark, companyId: number, canEdit: boolean): string {
  const f = mark.fix;
  if (f.kind === "group") return `#/item-groups?open=${f.id}`;
  if (f.kind === "party") return `#/companies/${companyId}/ledgers`;
  if (f.kind === "bom") return `#/boms?form=new&item=${row.id}`;
  return canEdit ? `#/items?form=${row.id}&section=${f.section}` : `#/items?view=${row.id}`;
}

function go(e: React.MouseEvent, href: string) {
  if (e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  openTab(href);
}

export function ItemSetupCheckPage({ companyId, canEdit }: { companyId: number; canEdit: boolean }) {
  const [items, setItems] = useKept("ItemSetup.items", "in_use");
  const [branch, setBranch] = useKept("ItemSetup.branch", "");
  const [check, setCheck] = useKept("ItemSetup.check", "");
  const [area, setArea] = useKept("ItemSetup.area", "");
  const [group, setGroup] = useKept("ItemSetup.group", "");
  const [fulfilment, setFulfilment] = useKept("ItemSetup.fulfilment", "");
  const [skipped, setSkipped] = useKept("ItemSetup.skipped", false);
  const [page, setPage] = useKept("ItemSetup.page", 1);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>("");
  const [marking, setMarking] = useState<Row | null>(null);
  const [again, setAgain] = useState(0);
  const { groups } = useItemGroups();
  const paths = useMemo(() => groupPaths(groups), [groups]);

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "code",
        label: "Item Code",
        fixed: true,
        search: "q_code",
        cell: (r) => (
          <a href={`#/items?view=${r.id}`} onClick={(e) => go(e, `#/items?view=${r.id}`)}>
            {r.item_number}
          </a>
        ),
        text: (r) => r.item_number,
      },
      { key: "name", label: "Item Name", standard: true, search: "q_name", cell: (r) => r.name, text: (r) => r.name },
      { key: "group", label: "Item Group", standard: true, search: "q_group", cell: (r) => r.group, text: (r) => r.group },
      {
        key: "fulfilment",
        label: "Main Fulfilment",
        standard: true,
        search: "q_fulfilment",
        cell: (r) => (r.fulfilment_code ? r.fulfilment : <span className="small">Not Set</span>),
        text: (r) => r.fulfilment,
      },
      {
        key: "missing",
        label: "Missing",
        standard: true,
        search: "q_missing",
        cell: (r) => (
          <span className="setup-marks">
            {r.marks.map((m) => {
              const href = fixHref(r, m, companyId, canEdit);
              return (
                <a
                  key={m.code}
                  href={href}
                  onClick={(e) => go(e, href)}
                  className={`pill ${m.skipped ? "" : m.amber ? "warn" : "bad"}`}
                  title={m.skipped ? `Marked not needed${m.reason ? `: ${m.reason}` : ""}` : "Open where this is set"}
                >
                  {m.label}
                  {m.skipped ? " (not needed)" : ""}
                </a>
              );
            })}
          </span>
        ),
        text: (r) =>
          r.marks
            .filter((m) => !m.skipped)
            .map((m) => m.label)
            .join(", "),
      },
      { key: "count", label: "Count", standard: true, num: true, cell: (r) => r.count, text: (r) => String(r.count) },
    ],
    [companyId, canEdit],
  );
  const columns = useColumns<Row>("item-setup-check", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("ItemSetup.columns", shown, setPage);

  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(more);
      q.set("items", items);
      if (branch) q.set("branch", branch);
      if (check) q.set("check", check);
      if (area) q.set("area", area);
      if (group) q.set("group", group);
      if (fulfilment) q.set("fulfilment", fulfilment);
      if (skipped) q.set("skipped", "1");
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      return `v1/companies/${companyId}/item-setup-check/?${q}`;
    },
    [companyId, items, branch, check, area, group, fulfilment, skipped, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    api<Data>(query({ page: String(page) })).then(setData, (e) => {
      // Never leave the last answer on screen under a search it does not match.
      setData(null);
      setError(e);
    });
  }, [query, page, again]);

  const title = "Item Setup Check";
  const checkName = data?.checks.find((c) => c.code === check);
  const scope = [
    data?.company_name,
    items === "all" ? "All active items" : "Items in use",
    data?.branch_name,
    checkName ? `${checkName.code} ${checkName.label}` : "",
    area ? data?.areas.find((a) => a.key === area)?.label : "",
    group ? paths.get(Number(group)) : "",
  ]
    .filter(Boolean)
    .join(" · ");
  // Print, PDF and Excel take every item, not just this page.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Data>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);
  const scheduleParams = useMemo(() => {
    const p: Record<string, string> = { items };
    if (branch) p.branch = branch;
    if (check) p.check = check;
    if (area) p.area = area;
    if (group) p.group = group;
    if (fulfilment) p.fulfilment = fulfilment;
    return p;
  }, [items, branch, check, area, group, fulfilment]);
  const schedule = useScheduleEmail({ report: "item-setup-check", title, company: companyId, params: scheduleParams, settings: scope || "Items in use" });

  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const t = data?.tiles;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: items whose setup is not complete, so planning, orders, posting or GST cannot run on their own. Each mark is one thing to fill in.`}
        actions={
          <>
            {printing.menu([columns.item, ...printing.items, excel, schedule.item])}
            {schedule.panel}
          </>
        }
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Items
            <Combobox ariaLabel="Items" options={ITEMS} value={items} onChange={(v) => change(setItems)(v || "in_use")} />
          </label>
          <label>
            Branch
            <Combobox
              ariaLabel="Branch"
              options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              empty="All branches"
              onChange={change(setBranch)}
            />
          </label>
          <label>
            Check
            <Combobox
              ariaLabel="Check"
              options={(data?.checks ?? []).map((c) => ({ value: c.code, label: `${c.code} ${c.label}`, hint: c.area_label }))}
              value={check}
              empty="All checks"
              onChange={change(setCheck)}
            />
          </label>
          <label>
            Item Group
            <Combobox
              ariaLabel="Item Group"
              options={groups.map((g) => ({ value: String(g.id), label: paths.get(g.id) ?? g.name }))}
              value={group}
              empty="All groups"
              onChange={change(setGroup)}
            />
          </label>
          <label>
            Main Fulfilment
            <Combobox ariaLabel="Main Fulfilment" options={FULFILMENTS} value={fulfilment} empty="All" onChange={change(setFulfilment)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={skipped} onChange={(e) => change(setSkipped)(e.target.checked)} /> Show Marked Not Needed
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {t && data && (
        <div className="stats setup-tiles">
          <div className={`stat pick${area === "" ? " on" : ""}`} role="button" tabIndex={0} onClick={() => change(setArea)("")} onKeyDown={(e) => e.key === "Enter" && change(setArea)("")}>
            <span className="stat-label">Items Checked</span>
            <span className="stat-value">{t.checked.toLocaleString("en-IN")}</span>
            <span className="stat-note">{items === "in_use" ? "in use in this company" : "all active items"}</span>
          </div>
          {data.areas.map((a) => {
            const n = t.areas[a.key] ?? 0;
            return (
              <div
                key={a.key}
                className={`stat pick${n ? " bad" : ""}${area === a.key ? " on" : ""}`}
                role="button"
                tabIndex={0}
                title={`Show only ${a.label}`}
                onClick={() => change(setArea)(area === a.key ? "" : a.key)}
                onKeyDown={(e) => e.key === "Enter" && change(setArea)(area === a.key ? "" : a.key)}
              >
                <span className="stat-label">{a.label}</span>
                <span className={`stat-value${n ? " bad" : ""}`}>{n.toLocaleString("en-IN")}</span>
                <span className="stat-note">items: {AREA_NOTES[a.key]}</span>
              </div>
            );
          })}
          <div className="stat">
            <span className="stat-label">Complete</span>
            <span className="stat-value ok">{t.complete.toLocaleString("en-IN")}</span>
            <span className="stat-note">items with nothing missing</span>
          </div>
        </div>
      )}
      <table className="report pick" data-title={title}>
        <thead>
          <tr>
            {shown.map((c) => (
              <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                {columns.heading(c)}
              </th>
            ))}
            <th className="no-print" data-no-search="" />
          </tr>
          <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
        </thead>
        <tbody>
          {data && data.results.length === 0 && (
            <tr>
              <td colSpan={shown.length + 1} className="small">
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "Nothing is missing on these items."}
              </td>
            </tr>
          )}
          {data?.results.map((r) => {
            const first = r.marks.find((m) => !m.skipped) ?? r.marks[0];
            const href = first ? fixHref(r, first, companyId, canEdit) : `#/items?view=${r.id}`;
            return (
              <tr key={r.id}>
                {shown.map((c) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {c.cell(r)}
                  </td>
                ))}
                <td className="no-print nowrap">
                  <button type="button" className="link" title="Open where the first mark is set" onClick={() => openTab(href)}>
                    Fix ›
                  </button>
                  {data.may_skip && (
                    <button type="button" className="link" onClick={() => setMarking(r)}>
                      Mark Not Needed…
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <Pager data={data} noun="items" onPage={setPage} />
      <p className="small no-print">
        Red marks stop or skip the automatic step; amber ones let it run with a guess (expected date = order date, rate 0). Click a mark, or "Fix ›" for the first one, to
        open where it is set: the item at that section, its item group's ledgers, the company's ledgers, or a new BOM. Click a box above to show one area only.
      </p>
      <Fold title="What Is Checked" summary={`${data?.checks.length ?? 16} checks: which items each looks at, and what stops without it`}>
        {data && (
          <table className="report">
            <thead>
              <tr>
                <th>No</th>
                <th>Mark</th>
                <th>Checked On</th>
                <th>What Stops Without It</th>
              </tr>
            </thead>
            <tbody>
              {data.checks.map((c) => (
                <tr key={c.code}>
                  <td>{c.code}</td>
                  <td>
                    <span className={`pill ${c.amber ? "warn" : "bad"}`}>{c.label}</span>
                  </td>
                  <td>{c.applies}</td>
                  <td>{c.stops}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Fold>
      {marking && (
        <NotNeeded
          companyId={companyId}
          row={marking}
          onClose={(changed) => {
            setMarking(null);
            if (changed) setAgain((n) => n + 1);
          }}
        />
      )}
    </section>
  );
}

/** "Not Needed…" (Owner only): tick the marks this item does not need in this company, with a reason. */
function NotNeeded({ companyId, row, onClose }: { companyId: number; row: Row; onClose: (changed: boolean) => void }) {
  const [ticked, setTicked] = useState<Record<string, boolean>>(() => Object.fromEntries(row.marks.map((m) => [m.code, m.skipped])));
  const [reason, setReason] = useState(row.marks.find((m) => m.reason)?.reason ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>("");
  const save = async () => {
    setBusy(true);
    setError("");
    const url = `v1/companies/${companyId}/item-setup-check/skip/`;
    try {
      for (const m of row.marks) {
        if (ticked[m.code] && (!m.skipped || m.reason !== reason)) await api(url, { item: row.id, check: m.code, reason });
        if (!ticked[m.code] && m.skipped) await api(`${url}?item=${row.id}&check=${m.code}`, undefined, "DELETE");
      }
      onClose(true);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  };
  return (
    <div className="popup-back" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose(false)}>
      <div className="popup" role="dialog" aria-label="Mark Not Needed">
        <h3>
          Mark Not Needed: {row.item_number} {row.name}
        </h3>
        <p className="small">Tick what this item never needs in this company. It is hidden from the report until "Show Marked Not Needed" is ticked.</p>
        {row.marks.map((m) => (
          <label key={m.code} className="check">
            <input type="checkbox" checked={!!ticked[m.code]} onChange={(e) => setTicked({ ...ticked, [m.code]: e.target.checked })} /> {m.code} {m.label}
          </label>
        ))}
        <label>
          Reason
          <input value={reason} maxLength={200} placeholder="e.g. bought only on demand, never planned" onChange={(e) => setReason(e.target.value)} />
        </label>
        <ErrorNote error={error} />
        <div className="popup-actions">
          <button type="button" disabled={busy} onClick={save}>
            Save
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => onClose(false)}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
