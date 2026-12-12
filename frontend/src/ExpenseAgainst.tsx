import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { ErrorNote } from "./ErrorNote";
import { Fold, openTab } from "./Master";
import { dmy } from "./Reports";

/** "Expense Against" on a bill without goods receipt (Sidharth, 2026-12-01, previews
 * mockups/expense-tracking/1-3, approved): the submitted Purchase Invoices or Sales Invoices a
 * freight, loading, clearing or bagging bill was spent for, each with its amount before GST.
 * Tracking only: nothing posts. Saved with the draft (DirectBills.tsx), and changed on a
 * submitted bill with "Change" here (PUT v1/purchase-invoices/<id>/expense-against/, served by
 * buying/expense_against.py). The bill it points to lists it in its Connections. */

export type AgainstRow = {
  kind: "purchase_invoice" | "sales_invoice";
  kind_label?: string;
  bill: number;
  number: string;
  party: string;
  date: string | null;
  value: string;
  amount: string;
};
/** A line being typed: the bill may still be empty. */
export type AgainstDraft = { key: number; kind: AgainstRow["kind"]; bill: string; picked: AgainstRow | null; amount: string };

const KINDS = [
  { value: "purchase_invoice", label: "Purchase Invoice" },
  { value: "sales_invoice", label: "Sales Invoice" },
];
const PAGES: Record<string, string> = { purchase_invoice: "purchase-invoices", sales_invoice: "sales-invoices" };
const num = (v: string) => Number(v) || 0;
const r2 = (n: number) => Math.round(n * 100) / 100;
let nextKey = 1;

export const draftsOf = (rows: AgainstRow[] | undefined): AgainstDraft[] =>
  (rows ?? []).map((r) => ({ key: nextKey++, kind: r.kind, bill: String(r.bill), picked: r, amount: r.amount }));
/** What the server takes: lines with a bill picked; a lone line's blank amount means the whole bill. */
export const againstBody = (rows: AgainstDraft[]) =>
  rows.filter((r) => r.bill).map((r) => ({ kind: r.kind, bill: Number(r.bill), amount: r.amount === "" ? null : r.amount }));

const billHref = (companyId: number, r: { kind: string; bill: number }) => `#/companies/${companyId}/${PAGES[r.kind]}?view=${r.bill}`;
const facts = (r: AgainstRow | null) => (r ? [r.party, dmy(r.date), `₹${money(r.value)}`].filter(Boolean).join(" · ") : "");

/** One line's bill picker: submitted bills of the company, searched on the server as one types. */
function BillPicker(props: { companyId: number; selfId: number | null; line: AgainstDraft; onPick: (r: AgainstRow | null) => void }) {
  const { companyId, selfId, line } = props;
  const [found, setFound] = useState<AgainstRow[]>([]);
  const [typed, setTyped] = useState("");
  const asked = useRef(0);
  useEffect(() => {
    const n = ++asked.current;
    const wait = setTimeout(() => {
      const q = new URLSearchParams({ kind: line.kind, q: typed });
      if (selfId) q.set("not", String(selfId));
      api<AgainstRow[]>(`v1/companies/${companyId}/expense-against/bills/?${q}`).then(
        (rows) => n === asked.current && setFound(rows),
        () => undefined,
      );
    }, 250);
    return () => clearTimeout(wait);
  }, [companyId, selfId, line.kind, typed]);
  const options = [...(line.picked && !found.some((f) => f.bill === line.picked?.bill) ? [line.picked] : []), ...found].map((r) => ({
    value: String(r.bill),
    label: r.number,
    hint: `· ${r.party}`,
  }));
  return (
    <Combobox
      ariaLabel="Bill"
      value={line.bill}
      options={options}
      placeholder="Type a number or party"
      onType={setTyped}
      onChange={(v) => props.onPick([...(line.picked ? [line.picked] : []), ...found].find((r) => String(r.bill) === v) ?? null)}
    />
  );
}

/** The lines, editable: Against, Bill, what the bill is, Amount, Remove; "+ Add Another"; the total. */
export function AgainstEditor(props: { companyId: number; selfId: number | null; taxable: number; stockCost?: number; rows: AgainstDraft[]; onChange: (rows: AgainstDraft[]) => void }) {
  const { companyId, selfId, taxable, rows, onChange } = props;
  const change = (key: number, patch: Partial<AgainstDraft>) => onChange(rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const others = (key: number) => rows.filter((r) => r.key !== key).reduce((s, r) => s + num(r.amount), 0);
  const total = r2(rows.filter((r) => r.bill).reduce((s, r) => s + (r.amount === "" && rows.length === 1 ? taxable : num(r.amount)), 0));
  return (
    <>
      <table className="grid against-lines">
        <thead>
          <tr>
            <th>Against</th>
            <th>Bill</th>
            <th>Party · Date · Bill Value</th>
            <th className="num">Amount ₹</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="against-kind">
                <Combobox ariaLabel="Against" value={r.kind} options={KINDS} onChange={(v) => v !== r.kind && change(r.key, { kind: v as AgainstRow["kind"], bill: "", picked: null })} />
              </td>
              <td className="against-bill">
                <BillPicker
                  companyId={companyId}
                  selfId={selfId}
                  line={r}
                  onPick={(picked) => {
                    // The first bill picked takes what is left of this bill, before GST.
                    const left = r2(taxable - others(r.key));
                    change(r.key, { bill: picked ? String(picked.bill) : "", picked, amount: r.amount || (picked && left > 0 ? left.toFixed(2) : "") });
                  }}
                />
              </td>
              <td className="small">{facts(r.picked)}</td>
              <td className="num against-amount">
                <input inputMode="decimal" aria-label="Amount" value={r.amount} placeholder={rows.length === 1 ? "Whole bill" : ""} onChange={(e) => change(r.key, { amount: e.target.value })} />
              </td>
              <td>
                <button type="button" className="link danger" onClick={() => onChange(rows.filter((x) => x.key !== r.key))}>
                  Remove
                </button>
              </td>
            </tr>
          ))}
          {rows.length > 0 && (
            <tr className="against-total">
              <td colSpan={3} />
              <td className="num">
                <b>{money(total)}</b>
                <span className="small"> of {money(taxable)}</span>
              </td>
              <td />
            </tr>
          )}
        </tbody>
      </table>
      <p>
        <button type="button" className="link" onClick={() => onChange([...rows, { key: nextKey++, kind: "purchase_invoice", bill: "", picked: null, amount: "" }])}>
          {rows.length ? "+ Add Another" : "+ Add"}
        </button>
      </p>
      {props.stockCost ? (
        <p className="small">
          ₹{money(String(props.stockCost))} of this bill goes into the cost of goods (its charge items' "Add to Stock Cost"). Pick the submitted Purchase Invoice of the goods it
          was spent for. One line takes all of it; with several, give each its amount, adding up to ₹{money(String(props.stockCost))}. The cost follows the goods: stock still
          held is revalued, goods already used take their share into the ledger that booked the use.
        </p>
      ) : (
        <p className="small">
          Pick the submitted Purchase Invoice or Sales Invoice this bill was spent for. One line takes the whole bill before GST; with several, give each its amount. The
          amounts may come to less than the bill but not more. For tracking only: the entries, stock cost and GST do not change.
        </p>
      )}
    </>
  );
}

/** On the draft form: the editor in its box. */
export function AgainstFormBox(props: { companyId: number; selfId: number | null; taxable: number; stockCost?: number; rows: AgainstDraft[]; onChange: (rows: AgainstDraft[]) => void }) {
  const picked = props.rows.filter((r) => r.bill).length;
  // A bill whose charges go into stock cost names the goods (2026-12-12, preview freight-into-cost/1).
  const title = props.stockCost ? "Goods This Cost Is For" : "Expense Against";
  return (
    <Fold title={title} open={props.rows.length > 0 || !!props.stockCost} summary={picked ? `${picked} ${picked === 1 ? "bill" : "bills"}` : props.stockCost ? "Required" : "Optional"}>
      <AgainstEditor {...props} />
    </Fold>
  );
}

/** On a submitted bill: the lines as links, and "Change" for those who may enter bills. */
export function AgainstViewBox<T>(props: {
  companyId: number;
  billId: number;
  taxable: string;
  stockCost?: number;
  rows: AgainstRow[];
  canChange: boolean;
  onSaved: (bill: T) => void;
}) {
  const { companyId, billId, rows } = props;
  const [editing, setEditing] = useState<AgainstDraft[] | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const total = rows.reduce((s, r) => s + num(r.amount), 0);
  const save = async () => {
    if (!editing) return;
    setBusy(true);
    setError("");
    try {
      const done = await api<T>(`v1/purchase-invoices/${billId}/expense-against/`, { against: againstBody(editing) }, "PUT");
      setEditing(null);
      props.onSaved(done);
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const summary = rows.length ? `₹${money(total)} against ${rows.length} ${rows.length === 1 ? "bill" : "bills"}` : "None";
  return (
    <Fold title={props.stockCost ? "Goods This Cost Is For" : "Expense Against"} open={rows.length > 0 || !!editing} summary={summary}>
      <ErrorNote error={error} />
      {editing ? (
        <>
          <AgainstEditor companyId={companyId} selfId={billId} taxable={num(props.taxable)} stockCost={props.stockCost} rows={editing} onChange={setEditing} />
          <p className="against-buttons">
            <button type="button" disabled={busy} onClick={save}>
              Save
            </button>
            <button type="button" className="link" disabled={busy} onClick={() => (setEditing(null), setError(""))}>
              Cancel
            </button>
          </p>
        </>
      ) : (
        <>
          {rows.length > 0 ? (
            <table className="grid against-lines">
              <thead>
                <tr>
                  <th>Against</th>
                  <th>Bill</th>
                  <th>Party · Date · Bill Value</th>
                  <th className="num">Amount ₹</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.kind}-${r.bill}`}>
                    <td>{r.kind_label}</td>
                    <td>
                      <a
                        href={billHref(companyId, r)}
                        onClick={(e) => {
                          if (e.ctrlKey || e.metaKey) return;
                          e.preventDefault();
                          openTab(billHref(companyId, r));
                        }}
                      >
                        {r.number}
                      </a>
                    </td>
                    <td className="small">{facts(r)}</td>
                    <td className="num">{money(r.amount)}</td>
                  </tr>
                ))}
                <tr className="against-total">
                  <td colSpan={3} />
                  <td className="num">
                    <b>{money(total)}</b>
                    <span className="small"> of {money(props.taxable)}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          ) : (
            <p className="small">Not tracked against any purchase or sales bill.</p>
          )}
          {props.canChange && (
            <p>
              <button type="button" className="link" onClick={() => setEditing(rows.length ? draftsOf(rows) : [{ key: nextKey++, kind: "purchase_invoice", bill: "", picked: null, amount: "" }])}>
                {rows.length ? "Change" : "+ Add"}
              </button>
            </p>
          )}
          {props.stockCost ? (
            <p className="small">
              This bill's ₹{money(String(props.stockCost))} went into the cost of these goods (see "Where The Extra Cost Went"). Locked after Submit: to change, cancel the bill
              and enter it again.
            </p>
          ) : (
            <p className="small">For tracking only: the entries, stock cost and GST do not change. Tags can be added or changed after Submit; each change shows in Activity.</p>
          )}
        </>
      )}
    </Fold>
  );
}
