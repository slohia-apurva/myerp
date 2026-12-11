import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { groupPaths, useItemGroups } from "./ItemGroups";
import { useKept } from "./Keep";
import { hashParam, openTab } from "./Master";
import { ownUseBase } from "./OwnUse";

/** Entry › Stock › Month-End Consumables (Sidharth, 2026-12-11, preview mockups/consumables/5).
 * Consumables are booked as used when they come in; at month end the stores people type what is
 * counted, and "Make Consumption Entry" makes one draft Own Use for the difference (quantity only,
 * no books entry). When that draft exists the button reads "Open Saved Draft". */

type Row = {
  item: number;
  item_number: string;
  item_name: string;
  item_group: string;
  unit_name: string;
  opening: string;
  received: string;
  issued: string;
  books: string;
};
type Data = {
  company_name: string;
  month: string;
  month_label: string;
  date: string;
  branches: { id: number; name: string }[];
  branch?: number;
  branch_name?: string;
  rows: Row[];
  draft: { id: number } | null;
  submitted: { id: number; number: string } | null;
};

const num = (s: string) => Number(s || 0);
const plain = (n: number) => String(Number(n.toFixed(6)));

export function MonthEndConsumablesPage({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [branch, setBranch] = useKept("MonthEnd.branch", hashParam("branch") ?? "");
  const [month, setMonth] = useKept("MonthEnd.month", hashParam("month") ?? "");
  const [group, setGroup] = useKept("MonthEnd.group", "");
  const [counted, setCounted] = useState<Record<number, string>>({});
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const { groups } = useItemGroups();
  const paths = useMemo(() => groupPaths(groups), [groups]);

  useEffect(() => {
    const q = new URLSearchParams();
    if (branch) q.set("branch", branch);
    if (month) q.set("month", month);
    if (group) q.set("group", group);
    api<Data>(`v1/companies/${companyId}/month-end-consumables/?${q}`).then(
      (d) => {
        setData(d);
        setError(null);
        if (!month) setMonth(d.month);
        if (!branch && d.branch) setBranch(String(d.branch));
      },
      (e) => setError(e),
    );
  }, [companyId, branch, month, group]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = data?.rows ?? [];
  const used = (r: Row) => (counted[r.item] === undefined || counted[r.item] === "" ? null : num(r.books) - num(counted[r.item]));
  const done = rows.filter((r) => used(r) !== null).length;
  const over = rows.filter((r) => (used(r) ?? 0) < 0);

  const printing = usePrintMenu({
    title: `Month-End Consumables, ${data?.month_label ?? ""}`,
    scope: data?.branch_name ?? "",
  });

  const make = async () => {
    if (!data) return;
    if (data.draft) {
      openTab(`${ownUseBase(companyId)}?view=${data.draft.id}`);
      return;
    }
    setBusy(true);
    try {
      const made = await api<{ id: number }>(`v1/companies/${companyId}/month-end-consumables/`, {
        branch: Number(branch),
        month: data.month,
        counts: rows.filter((r) => used(r) !== null).map((r) => ({ item: r.item, counted: counted[r.item] })),
      });
      openTab(`${ownUseBase(companyId)}?view=${made.id}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const ready = !!data && rows.length > 0 && done === rows.length && over.length === 0;
  return (
    <>
      <PageHeader
        title="Month-End Consumables"
        sub={data ? `${data.branch_name ?? ""} · ${data.month_label}` : undefined}
        actions={
          <>
            <button type="button" className="link" onClick={() => closeThisTab(() => (window.location.hash = `#/companies/${companyId}/own-use`))}>
              Close
            </button>
            {printing.menu(printing.items)}
            {canCreate && (
              <button type="button" disabled={busy || (!data?.draft && !ready)} onClick={make}>
                {data?.draft ? "Open Saved Draft" : "Make Consumption Entry"}
              </button>
            )}
          </>
        }
      />
      {printing.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Branch
            <Combobox
              ariaLabel="Branch"
              options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              onChange={(v) => {
                setBranch(v);
                setCounted({});
              }}
            />
          </label>
          <label>
            Month
            <input
              type="month"
              value={month}
              onChange={(e) => {
                setMonth(e.target.value);
                setCounted({});
              }}
            />
          </label>
          <label>
            Item Group
            <Combobox
              ariaLabel="Item Group"
              options={groups.map((g) => ({ value: String(g.id), label: paths.get(g.id) ?? g.name }))}
              value={group}
              empty="All consumables"
              onChange={setGroup}
            />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {data?.submitted && (
        <p className="small">
          This month's consumption entry was submitted as{" "}
          <a href={`${ownUseBase(companyId)}?view=${data.submitted.id}`}>{data.submitted.number}</a>; its quantities are in "Issued".
        </p>
      )}
      <Section title={`Consumables · ${rows.length} items · counted ${done} of ${rows.length}`}>
        {rows.length === 0 ? (
          <p className="small">No consumable had stock or movement in this branch in {data?.month_label ?? "this month"}.</p>
        ) : (
          <table className="grid po-lines">
            <thead>
              <tr>
                <th>Item Code</th>
                <th>Item</th>
                <th>Item Group</th>
                <th>Unit</th>
                <th className="num">Opening</th>
                <th className="num">Received</th>
                <th className="num">Issued</th>
                <th className="num">In Books</th>
                <th className="num">
                  Counted <span className="req-star">*</span>
                </th>
                <th className="num">Consumed</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const u = used(r);
                return (
                  <tr key={r.item}>
                    <td>{r.item_number}</td>
                    <td>{r.item_name}</td>
                    <td>{r.item_group}</td>
                    <td>{r.unit_name}</td>
                    <td className="num">{r.opening}</td>
                    <td className="num">{r.received}</td>
                    <td className="num">{r.issued}</td>
                    <td className="num">{r.books}</td>
                    <td className="num">
                      <input
                        className="num"
                        inputMode="decimal"
                        aria-label={`Counted ${r.item_name}`}
                        value={counted[r.item] ?? ""}
                        disabled={!!data?.draft}
                        onChange={(e) => setCounted({ ...counted, [r.item]: e.target.value })}
                        style={{ width: "8em" }}
                      />
                    </td>
                    <td className="num">{u === null ? "" : u < 0 ? <span className="pill bad">More Than In Books</span> : u === 0 ? "nil" : <b>{plain(u)}</b>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <p className="small">
          Type what is counted for every item. "Make Consumption Entry" makes one draft Own Use, dated {data?.date ?? "the month's last day"}, for
          what the books hold less what is counted; it moves quantity only, with no ledger entry, and is submitted as usual. More counted than
          in the books is a gain: that is a Stock Adjustment (Owner only).
        </p>
      </Section>
    </>
  );
}
