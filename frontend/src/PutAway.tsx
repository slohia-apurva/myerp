import { useEffect, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";

/** The Goods Receipt's "Put away into bins", for every entry that brings goods in (Sidharth,
 * 2026-12-08: "entry screens should not look different in each entry"; mockups/bags-everywhere/2).
 * One line per item; its rows give Bin, Batch No (a new one typed with its Mfg Date and Expiry),
 * Packages × Package Type × Qty per Package (all a must: every bag is numbered on Submit) and,
 * where the entry values goods (Opening Stock), Rate ₹. Bags of another weight are another row.
 * The rows fold to one line with "Edit bins". Used by Stock Receipt and Opening Stock. */

export type BatchRow = {
  id: number;
  number: string;
  mfg_date: string | null;
  expiry_date: string | null;
};
/** batch: "" (none), "b<id>" (in the Batches master) or "n<number>" (new, made on Submit). */
export type PutRow = {
  key: number;
  location: string;
  batch: string;
  mfg: string;
  expiry: string;
  pkgs: string;
  pkgType: string;
  pkgQty: string;
  rate: string;
};
type Option = { value: string; label: string; hint?: string };

let nextKey = 1;
export const newKey = () => nextKey++;
export const emptyPut = (from?: Partial<PutRow>): PutRow => ({
  key: nextKey++,
  location: from?.location ?? "",
  batch: from?.batch ?? "",
  mfg: "",
  expiry: "",
  pkgs: "",
  pkgType: from?.pkgType ?? "bag",
  pkgQty: "",
  rate: from?.rate ?? "",
});

const num = (v: string) => Number(v || 0);
const round6 = (n: number) => Math.round(n * 1e6) / 1e6;
export const q3 = (n: number | string) =>
  Number(n || 0).toLocaleString("en-IN", {
    minimumFractionDigits: 3,
    maximumFractionDigits: 3,
  });
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
export const putQty = (r: PutRow) => round6(num(r.pkgs) * num(r.pkgQty));
export const putAmount = (r: PutRow) => Math.round(putQty(r) * num(r.rate) * 100) / 100;
export const putsQty = (rows: PutRow[]) => round6(rows.reduce((s, r) => s + putQty(r), 0));
export const putsAmount = (rows: PutRow[]) => Math.round(rows.reduce((s, r) => s + putAmount(r), 0) * 100) / 100;
const bagCount = (rows: PutRow[]) => rows.reduce((s, r) => s + num(r.pkgs), 0);

/** The batch number a row sends: the picked batch's number, or the new one typed. */
export const batchNumberOf = (r: PutRow, batches: BatchRow[]) => (r.batch.startsWith("b") ? (batches.find((b) => `b${b.id}` === r.batch)?.number ?? "") : r.batch.slice(1));
/** A saved row's batch back into the picker's value. */
export const savedBatch = (batch: number | null, number: string) => (batch ? `b${batch}` : number ? `n${number}` : "");

/** A typed new batch that is already in the Batches master is that batch. */
const known = (v: string, batches: BatchRow[]) => {
  if (!v.startsWith("n")) return v;
  const found = batches.find((b) => b.number.toLowerCase() === v.slice(1).toLowerCase());
  return found ? `b${found.id}` : v;
};

/** What is wrong with a line's rows, for its folded line ("" when fine). */
export function putProblem(rows: PutRow[], opts: { batchTracked: boolean; needBin: boolean; rate?: boolean }): string {
  if (!rows.length) return "no bins";
  if (opts.needBin && rows.some((r) => !r.location)) return "Bin missing";
  if (opts.batchTracked && rows.some((r) => !r.batch)) return "Batch No missing";
  if (rows.some((r) => !(num(r.pkgs) > 0 && r.pkgType && num(r.pkgQty) > 0))) return "bags missing";
  if (opts.rate && rows.some((r) => r.rate === "")) return "Rate missing";
  return "";
}

/** Each item's batches, fetched once per item. */
export function useBatches(itemIds: string[]) {
  const [batches, setBatches] = useState<Record<string, BatchRow[]>>({});
  const key = [...new Set(itemIds.filter(Boolean))].sort().join(",");
  useEffect(() => {
    key
      .split(",")
      .filter((id) => id && !(id in batches))
      .forEach((id) =>
        api<BatchRow[]>(`v1/batches/?item=${id}`).then(
          (rows) => setBatches((b) => ({ ...b, [id]: rows })),
          () => setBatches((b) => ({ ...b, [id]: [] })),
        ),
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return batches;
}

type Common = {
  rows: PutRow[];
  unit: string;
  batchTracked: boolean;
  batches: BatchRow[];
  placeOptions: Option[];
  needBin: boolean;
  rate?: boolean;
};

/** The folded line under an item: "✓ Bins: 1,040.000 Kg · 1 bin · TB-2612-03 · 21 bags  Edit bins". */
export function PutAwayFolded(props: Common & { onEdit: () => void }) {
  const { unit } = props;
  const rows = props.rows.map((r) => ({
    ...r,
    batch: known(r.batch, props.batches),
  }));
  const problem = putProblem(rows, props);
  const bins = new Set(rows.map((r) => r.location).filter(Boolean)).size;
  const names = [...new Set(rows.map((r) => batchNumberOf(r, props.batches)).filter(Boolean))];
  const bags = bagCount(rows);
  const facts = [
    bins && `${bins} ${bins === 1 ? "bin" : "bins"}`,
    names.length && (names.length > 2 ? `${names.length} batches` : names.join(", ")),
    bags && `${bags} ${bags === 1 ? "bag" : "bags"}`,
  ].filter(Boolean);
  const what = `${q3(putsQty(rows))} ${unit}`;
  return (
    <div className={problem ? "grn-bins-line bad" : "grn-bins-line"}>
      <span className={problem ? "bad-note" : "ok-note"}>{problem ? `Bins: ${what} · ${problem}` : `✓ Bins: ${what}`}</span>
      <span className="small-inline">
        {facts.join(" · ")}
        <button type="button" className="link" onClick={props.onEdit}>
          Edit bins
        </button>
      </span>
    </div>
  );
}

export function PutAwayEditor(
  props: Common & {
    typeOptions: Option[];
    placeEmpty?: string;
    onChange: (key: number, patch: Partial<PutRow>) => void;
    onAdd: () => void;
    onRemove: (key: number) => void;
    onDone: () => void;
  },
) {
  const { unit } = props;
  const rows = props.rows.map((r) => ({
    ...r,
    batch: known(r.batch, props.batches),
  }));
  const problem = putProblem(rows, props);
  const typedNew = [...new Set(rows.filter((r) => r.batch.startsWith("n")).map((r) => r.batch.slice(1)))];
  const batchOptions = [
    ...props.batches.map((b) => ({
      value: `b${b.id}`,
      label: b.number,
      hint: b.expiry_date ? `exp ${shortDate(b.expiry_date)}` : undefined,
    })),
    ...typedNew.filter((n) => !props.batches.some((b) => b.number.toLowerCase() === n.toLowerCase())).map((n) => ({ value: `n${n}`, label: n, hint: "New batch" })),
  ];
  const bags = bagCount(rows);
  return (
    <div className="grn-put">
      <div className="grn-put-head">
        <b>Put away into bins</b>{" "}
        <span className="small-inline">
          · split the quantity across bins
          {props.batchTracked ? ", batches" : ""} and packages; bags of another weight are another row
        </span>
      </div>
      <div className="grn-put-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>{props.needBin ? <span className="req">Bin</span> : "Bin"}</th>
              {props.batchTracked && (
                <>
                  <th>
                    <span className="req">Batch No</span>
                  </th>
                  <th>Mfg Date / Expiry</th>
                </>
              )}
              <th className="num">
                <span className="req">Packages</span>
              </th>
              <th>
                <span className="req">Package Type</span>
              </th>
              <th className="num">
                <span className="req">Qty per Package</span>
              </th>
              <th className="num">Qty ({unit})</th>
              {props.rate && (
                <>
                  <th className="num">
                    <span className="req">Rate ₹</span>
                  </th>
                  <th className="num">Amount ₹</th>
                </>
              )}
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, n) => {
              const existing = r.batch.startsWith("b") ? props.batches.find((x) => `b${x.id}` === r.batch) : undefined;
              const isNew = r.batch.startsWith("n");
              return (
                <tr key={r.key}>
                  <td className="grn-bin">
                    <Combobox
                      value={r.location}
                      onChange={(v) => props.onChange(r.key, { location: v })}
                      ariaLabel={`Bin ${n + 1}`}
                      placeholder="Bin or area…"
                      empty={props.placeEmpty}
                      options={props.placeOptions}
                    />
                  </td>
                  {props.batchTracked && (
                    <>
                      <td className="grn-batch">
                        <Combobox
                          value={r.batch}
                          onChange={(v) => props.onChange(r.key, { batch: v })}
                          ariaLabel={`Batch ${n + 1}`}
                          placeholder="Pick or type a new one…"
                          options={batchOptions}
                          createHere={{
                            label: "New batch",
                            pick: (typed) => props.onChange(r.key, { batch: `n${typed}` }),
                          }}
                        />
                        {isNew && <span className="tag">New batch</span>}
                      </td>
                      <td>
                        <div className="grn-dates">
                          {isNew ? (
                            <>
                              <input
                                type="date"
                                aria-label={`Mfg date ${n + 1}`}
                                title="Mfg Date"
                                value={r.mfg}
                                onChange={(ev) =>
                                  props.onChange(r.key, {
                                    mfg: ev.target.value,
                                  })
                                }
                              />
                              <input
                                type="date"
                                aria-label={`Expiry ${n + 1}`}
                                title="Expiry"
                                value={r.expiry}
                                min={r.mfg || undefined}
                                onChange={(ev) =>
                                  props.onChange(r.key, {
                                    expiry: ev.target.value,
                                  })
                                }
                              />
                            </>
                          ) : (
                            <>
                              <span>{shortDate(existing?.mfg_date ?? null)}</span>
                              <span>{shortDate(existing?.expiry_date ?? null)}</span>
                            </>
                          )}
                        </div>
                      </td>
                    </>
                  )}
                  <td className="num grn-pk-n">
                    <input
                      inputMode="numeric"
                      aria-label={`Packages ${n + 1}`}
                      value={r.pkgs}
                      onChange={(ev) =>
                        props.onChange(r.key, {
                          pkgs: ev.target.value.replace(/\D/g, ""),
                        })
                      }
                    />
                  </td>
                  <td className="grn-pk-type">
                    <Combobox value={r.pkgType} onChange={(v) => props.onChange(r.key, { pkgType: v })} ariaLabel={`Package type ${n + 1}`} options={props.typeOptions} />
                  </td>
                  <td className="num">
                    <input inputMode="decimal" aria-label={`Qty per package ${n + 1}`} value={r.pkgQty} onChange={(ev) => props.onChange(r.key, { pkgQty: ev.target.value })} />
                  </td>
                  <td className="num">
                    <b>{q3(putQty(r))}</b>
                  </td>
                  {props.rate && (
                    <>
                      <td className="num">
                        <input inputMode="decimal" aria-label={`Rate ${n + 1}`} value={r.rate} onChange={(ev) => props.onChange(r.key, { rate: ev.target.value })} />
                      </td>
                      <td className="num">
                        {putAmount(r).toLocaleString("en-IN", {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </td>
                    </>
                  )}
                  <td>
                    {rows.length > 1 && (
                      <button type="button" className="link danger" title="Remove this bin" onClick={() => props.onRemove(r.key)}>
                        ×
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="grn-put-foot">
        <button type="button" className="link" onClick={props.onAdd}>
          + Add bin
        </button>
        <span className={problem ? "bad-note" : "ok-note"}>
          {problem ? "" : "✓ "}
          {bags} {bags === 1 ? "bag" : "bags"} · {q3(putsQty(rows))} {unit}
          {problem && ` · ${problem}`}
          <button type="button" className="grn-done" onClick={props.onDone}>
            Done
          </button>
        </span>
      </div>
    </div>
  );
}
