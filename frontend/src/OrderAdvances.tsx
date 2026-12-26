import { useState } from "react";
import { api } from "./api";
import { money } from "./Companies";
import { ErrorNote } from "./ErrorNote";
import { Fold, openTab } from "./Master";

/** "Advance Against Order" on a purchase invoice (Sidharth, 2026-12-26, preview mockups/order-advances/1):
 * advances paid against the bill's purchase orders. On a draft each shows what is left of it and
 * "Adjust Now", filled with all that is left up to what the bill leaves to pay; it can be lowered.
 * Submit adjusts it (buying/order_advances.py): nothing more posts, the bill is only settled.
 * The same box on a sales invoice (side "customer", preview mockups/order-advances/2): advances received
 * against its sales orders, up to the invoice (selling/order_advances.py). */

export type AdvanceRow = {
  advance: number;
  number: string;
  date: string;
  mode: string;
  order: number;
  order_number: string;
  currency: string;
  left: string | null;
  amount: string;
  chosen: boolean;
};
export type AdvanceBox = { rows: AdvanceRow[]; currency: string; net: string; adjusted: string; still_to_pay: string; untagged: string | null };

export const advanceKey = (r: { advance: number; order: number }) => `${r.advance}-${r.order}`;

/** What the form sends as "advances": only once the person changed a figure (else Submit fills in full). */
export function advancesBody(box: AdvanceBox | null | undefined, typed: Record<string, string> | null) {
  if (!box || !typed) return {};
  return { advances: box.rows.map((r) => ({ advance: r.advance, order: r.order, amount: typed[advanceKey(r)] || "0" })) };
}

const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join("-");

export function OrderAdvancesBox(props: {
  companyId: number;
  box: AdvanceBox | null | undefined;
  /** On the form: the typed figures (null = untouched) and their setter. */
  typed?: Record<string, string> | null;
  onType?: (next: Record<string, string>) => void;
  submitted?: boolean;
  /** The Owner's "Cancel adjustment" on a submitted bill: where to post it, and the bill it returns. */
  cancelUrl?: string;
  onCancelled?: (bill: unknown) => void;
  /** A supplier's bill (payments, purchase orders) or a customer's invoice (receipts, sales orders). */
  side?: "supplier" | "customer";
}) {
  const { companyId, box, typed, onType, submitted, cancelUrl, onCancelled, side = "supplier" } = props;
  const customer = side === "customer";
  const [asking, setAsking] = useState<string | null>(null);
  const [error, setError] = useState<unknown>("");
  if (!box) return null;
  const cancel = async (r: AdvanceRow) => {
    setError("");
    try {
      const bill = await api<unknown>(cancelUrl ?? "", { advance: r.advance, order: r.order });
      setAsking(null);
      onCancelled?.(bill);
    } catch (err) {
      setError(err);
    }
  };
  const cur = box.currency === "INR" ? "₹" : box.currency;
  const value = (r: AdvanceRow) => (typed ? (typed[advanceKey(r)] ?? r.amount) : r.amount);
  const adjusted = box.rows.reduce((n, r) => n + Number(value(r) || 0), 0);
  const vouchers = customer ? "receipts" : "payments";
  const orders = customer ? "sales-orders" : "purchase-orders";
  const openPayment = (id: number) => openTab(`#/companies/${companyId}/${vouchers}?view=${id}`);
  const openOrder = (id: number) => openTab(`#/companies/${companyId}/${orders}?view=${id}`);
  const span = submitted ? 2 : 3;
  return (
    <Fold title="Advance Against Order" open summary={adjusted ? `${cur} ${money(String(adjusted))} adjusted` : "none"}>
      <ErrorNote error={error} />
      {box.rows.length > 0 && (
        <div className="table-scroll">
          <table className="grid po-lines">
            <thead>
              <tr>
                <th>Advance</th>
                <th>Order</th>
                {!submitted && <th className="num">Left {cur}</th>}
                <th className="num">
                  {submitted ? "Adjusted" : "Adjust Now"} {cur}
                </th>
              </tr>
            </thead>
            <tbody>
              {box.rows.map((r) => (
                <tr key={advanceKey(r)}>
                  <td>
                    <a href={`#/companies/${companyId}/${vouchers}?view=${r.advance}`} onClick={(e) => (e.preventDefault(), openPayment(r.advance))}>
                      {r.number}
                    </a>
                    <div className="small">{`${dmy(r.date)} · ${r.mode}`}</div>
                  </td>
                  <td>
                    <a href={`#/companies/${companyId}/${orders}?view=${r.order}`} onClick={(e) => (e.preventDefault(), openOrder(r.order))}>
                      {r.order_number}
                    </a>
                  </td>
                  {!submitted && <td className="num">{r.left !== null ? money(r.left) : ""}</td>}
                  <td className="num">
                    {onType ? (
                      <input
                        className="num"
                        inputMode="decimal"
                        aria-label={`Adjust now of ${r.number}`}
                        value={value(r)}
                        onChange={(e) => onType({ ...Object.fromEntries(box.rows.map((x) => [advanceKey(x), value(x)])), [advanceKey(r)]: e.target.value })}
                      />
                    ) : (
                      <b>{money(r.amount)}</b>
                    )}
                    {cancelUrl && asking !== advanceKey(r) && (
                      <div className="no-print">
                        <button type="button" className="link danger" onClick={() => setAsking(advanceKey(r))}>
                          Cancel adjustment
                        </button>
                      </div>
                    )}
                    {cancelUrl && asking === advanceKey(r) && (
                      <div className="no-print small">
                        The advance is free again on its order and this {customer ? "invoice" : "bill"} is due again by this much. Nothing is posted.
                        <div className="buttons">
                          <button type="button" className="link" onClick={() => setAsking(null)}>
                            Keep it
                          </button>
                          <button type="button" className="link danger" onClick={() => cancel(r)}>
                            Cancel adjustment
                          </button>
                        </div>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={span - 1}>{customer ? "Invoice Total" : "Net Payable (after TDS)"}</td>
                <td className="num" colSpan={2}>
                  {money(box.net)}
                </td>
              </tr>
              <tr>
                <td colSpan={span - 1}>Less advance adjusted</td>
                <td className="num" colSpan={2}>
                  − {money(String(adjusted))}
                </td>
              </tr>
              <tr>
                <td colSpan={span - 1}>
                  <b>{customer ? "Still To Receive" : "Still To Pay"}</b>
                </td>
                <td className="num" colSpan={2}>
                  <b>{money(String(Number(box.net) - adjusted))}</b>
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      <p className="small">
        {customer
          ? submitted
            ? "Adjusted on Submit: nothing more was posted (the advance was credited to the customer when it came in). Accounts Receivable shows only what is still to receive on this invoice."
            : "Advances received against this invoice's sales orders. Adjust Now starts at all that is left, up to the invoice; it can be lowered (0 = not now). Submit adjusts it: nothing more posts, the invoice is only settled."
          : submitted
            ? "Adjusted on Submit: nothing more was posted (the advance was debited to the supplier when paid). Accounts Payable shows only what is still to pay on this bill."
            : "Advances paid against this bill's purchase orders. Adjust Now starts at all that is left, up to what the bill leaves to pay; it can be lowered (0 = not now). Submit adjusts it: nothing more posts, the bill is only settled."}
        {box.untagged &&
          (customer
            ? ` Also ${cur} ${money(box.untagged)} On Account from this customer for no particular order: set it off from Accounts Receivable.`
            : ` Also ${cur} ${money(box.untagged)} On Account with this supplier for no particular order: set it off from Accounts Payable.`)}
      </p>
    </Fold>
  );
}
