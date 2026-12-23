import { DEDUCTEE_TYPES } from "./Tds";
import { TdsCertificates } from "./TdsCertificates";
import { CountryPicker, PinPicker } from "./Pin";
import { Field, FieldBoxes, Fields, FieldStack, Section } from "./Brand";
import { openNewTab, SidePanel, SideRows } from "./Master";
import { PartyDocuments } from "./PartyDocuments";
import { PartyProducts, type PartyProduct } from "./PartyProducts";
import { Combobox } from "./Combobox";
import { InUseNote, isLocked, Locked, type LockInfo } from "./Lock";
import { useEffect, useState, type ReactNode } from "react";
import { api, type ApiError } from "./api";
import { useTransporterSearch } from "./Shipments";
import { creatable } from "./Create";
import { useCreditTerms } from "./CreditTerms";
import { useTermsSets } from "./Terms";
import { usePeopleSearch } from "./SalesPeople";
import { usePriceLists } from "./PriceLists";
import { PriceTable, rowFromServer, type PriceRow } from "./PriceLines";
import { money, type Company, StateSelect, useStates, type State } from "./Companies";
import { useReturns } from "./Refresh";
import { checkListOptions, useCheckLists } from "./QualityCheckLists";
import { ExportBox, exportRows, useDeclarations, type PartyExport } from "./ExportMasters";
import { Hint } from "./Hint";

/** Customer or supplier details kept beside a debtor or creditor ledger. */
export type PartyAddress = {
  label: string;
  address: string;
  pincode: string;
  city: string;
  state_code: string;
  country: string;
  gstin: string;
  is_billing: boolean;
  is_shipping: boolean;
  /** An overseas buyer's default notify party on export documents. */
  is_notify?: boolean;
};
export type PartyContact = {
  /** The shared person (Masters › Contacts): name, phone and email belong to it and
   * change on every party it is on. Empty for a person not saved yet. */
  contact?: number | null;
  /** The other parties this person is contact for (from the server). */
  shared_with?: string[];
  name: string;
  designation: string;
  phone: string;
  email: string;
  /** "Main": one per party. */
  is_primary: boolean;
  /** The other types: automated emails go to the contacts of the right type. */
  kinds: string[];
};

/** A supplier's bank account (Sidharth, 2026-12-08). Bank and branch come from the IFSC, never typed. */
export type PartyBankAccount = {
  /** Set once saved. */
  id?: number;
  /** From "Verify Account" on a line not saved yet: the next Save keeps the check. */
  verify_token?: string;
  holder_name: string;
  account_number: string;
  ifsc: string;
  /** Filled from the IFSC (read only). */
  bank_name: string;
  branch: string;
  is_main: boolean;
  /** "Verify Account" (paid Sandbox check): the holder name is then the bank's and locked. */
  verified_at?: string | null;
  /** The name typed before the check. */
  typed_name?: string;
  /** The bank's name does not look like the supplier's. */
  name_differs?: boolean;
};

/** What a contact is for, besides Main. Keep in step with CONTACT_KINDS in core/models.py. */
export const CONTACT_KINDS: [string, string][] = [
  ["accounts", "Accounting"],
  ["shipping", "Shipping"],
  ["purchase", "Purchase"],
  ["sales", "Sales"],
];
const kindLabel = (code: string) => CONTACT_KINDS.find(([k]) => k === code)?.[1] ?? code;
export type Party = PartyExport & {
  id?: number;
  name?: string;
  /** Companies that have a ledger for this party (shared by the group). */
  companies?: { id: number; name: string; ledger: number; side?: "customer" | "supplier" | "" }[];
  /** Given on Save the first time a company deals with the party as a customer or supplier. */
  customer_number: string;
  vendor_number: string;
  gst_type: string;
  gstin: string;
  pan: string;
  /** A customer's TAN: finds its TDS in our Form 26AS (Reports › Sales › TDS Deducted by Customers). */
  tan?: string;
  /** TDS as a supplier: blank deductee type is read from the PAN. */
  deductee_type?: string;
  /** A transporter with the 194C declaration: no TDS on its freight (code "T"). */
  transporter_declaration?: boolean;
  /** A transporter that charges GST on its own bill: its bills are not reverse charge. */
  forward_charge?: boolean;
  /** Suppliers who handle our exports: offered on export invoices (Sidharth, 2026-12-17). */
  customs_agent?: boolean;
  freight_forwarder?: boolean;
  state_code: string;
  country: string;
  /** An overseas party's own tax number (VAT number, ABN, LEI, EIN, USCC…); blank for Indian ones. */
  tax_number?: string;
  credit_limit: string;
  /** A customer's minimum order before GST, per company; a sales order below it is put On Hold. */
  min_order_value?: string;
  /** A customer's Invoice Discount %, per company: off the items before GST on orders and invoices. */
  invoice_discount_pct?: string;
  credit_term: number | null;
  credit_term_name?: string;
  /** A customer's Selling price list; its own item prices (below) win over it. */
  price_list?: number | null;
  price_list_name?: string;
  /** A supplier's Buying price list. */
  buying_price_list?: number | null;
  buying_price_list_name?: string;
  purchase_terms?: number | null;
  purchase_terms_name?: string;
  sales_terms?: number | null;
  sales_terms_name?: string;
  /** The customer's own rates, loaded and saved apart from the party (item_prices endpoint). */
  item_prices?: PriceRow[];
  salesman: number | null;
  salesman_name?: string;
  preferred_transporter?: number | null;
  preferred_transporter_name?: string;
  no_auto_reminders?: boolean;
  /** Supplier › Quality (Sidharth, 2026-12-12): checks added to everything checked it sends, until a date. Owner only. */
  qc_extra_checks?: number | null;
  qc_extra_checks_name?: string;
  qc_extra_until?: string | null;
  addresses: PartyAddress[];
  contacts: PartyContact[];
  /** Suppliers' bank accounts; a supplier may be saved without any (listed as missing on Party Verification). */
  bank_accounts?: PartyBankAccount[];
  products: PartyProduct[];
  lock?: LockInfo;
  /** Documents kept for the party (read only; the Documents tab saves its own). */
  document_count?: number;
};

/** The deductee type a PAN's 4th letter gives (C company, F firm, P/H individual or HUF). */
function panType(pan: string): string {
  if (pan.length !== 10) return "";
  const kind = { C: "company", F: "firm", P: "individual", H: "individual" }[pan[3]] ?? "others";
  return DEDUCTEE_TYPES.find((t) => t.value === kind)?.label ?? "";
}

export const GST_TYPES: [string, string][] = [
  ["regular", "Registered (regular)"],
  ["composition", "Registered (composition)"],
  ["unregistered", "Unregistered business"],
  ["consumer", "Consumer"],
  ["sez", "SEZ unit or developer"],
  ["overseas", "Overseas"],
];
const REGISTERED = ["regular", "composition", "sez"];

export const blankParty = (stateCode: string): Party => ({
  customer_number: "",
  vendor_number: "",
  gst_type: "unregistered",
  gstin: "",
  pan: "",
  state_code: stateCode,
  country: "India",
  tax_number: "",
  credit_limit: "",
  min_order_value: "",
  invoice_discount_pct: "",
  credit_term: null,
  salesman: null,
  preferred_transporter: null,
  addresses: [],
  contacts: [],
  bank_accounts: [],
  products: [],
});

const blankAddress = (stateCode: string): PartyAddress => ({
  label: "",
  address: "",
  pincode: "",
  city: "",
  state_code: stateCode,
  country: "India",
  gstin: "",
  is_billing: false,
  is_shipping: false,
});

const blankContact = (): PartyContact => ({ name: "", designation: "", phone: "", email: "", is_primary: false, kinds: [] });

/** A contact found by "Add Contact": a person kept once and shared by parties. */
type FoundContact = { id: number; name: string; phone: string; email: string; parties: { id: number; name: string }[] };

/** "Add Contact" on a party (Sidharth, 2026-12-11, mockups/shared-contacts): type a name,
 * phone or email to pick a person already kept (linked here, nothing typed twice), or
 * "New contact" to start one with the typed text. */
function AddContact(props: { taken: number[]; onAdd: (row: PartyContact, open: boolean) => void }) {
  const [typed, setTyped] = useState("");
  const [found, setFound] = useState<FoundContact[]>([]);
  useEffect(() => {
    const q = typed.trim();
    if (!q) {
      setFound([]);
      return;
    }
    const t = setTimeout(() => {
      api<FoundContact[]>(`v1/contacts/?q=${encodeURIComponent(q)}`).then(setFound, () => setFound([]));
    }, 250);
    return () => clearTimeout(t);
  }, [typed]);
  const options = found.map((c) => {
    const here = props.taken.includes(c.id);
    const others = c.parties.map((x) => x.name).join(", ");
    return {
      value: String(c.id),
      label: c.name,
      hint: [c.phone, c.email, here ? "already on this party" : others && `contact for ${others}`]
        .filter(Boolean)
        .join(" · "),
      search: `${c.phone.replace(/\D/g, "")} ${c.email}`,
    };
  });
  return (
    <Fields inset>
    <Field name="Add Contact" span={2}>
      <Combobox
        options={options}
        value=""
        placeholder="Type a name, phone or email"
        ariaLabel="Add Contact"
        onType={setTyped}
        onChange={(v) => {
          const c = found.find((x) => String(x.id) === v);
          if (!c || props.taken.includes(c.id)) return;
          const row: PartyContact = {
            ...blankContact(),
            contact: c.id,
            name: c.name,
            phone: c.phone,
            email: c.email,
            shared_with: c.parties.map((x) => x.name),
          };
          props.onAdd(row, false);
          setTyped("");
        }}
        createHere={{
          label: "New contact",
          pick: (text) => {
            const t = text.trim();
            const row = blankContact();
            if (t.includes("@")) row.email = t;
            else if (/^[+\d][\d\s-]*$/.test(t)) row.phone = t;
            else row.name = t;
            props.onAdd(row, true);
            setTyped("");
          },
        }}
      />
    </Field>
    </Fields>
  );
}

export type PartyTab = "none" | "general" | "details" | "addresses" | "contacts" | "banks" | "documents" | "products" | "prices" | "labels" | "extra";

/** The tab strip at the top of a customer/supplier ledger form. */
export function PartyTabBar(props: {
  tab: PartyTab;
  onTab: (t: PartyTab) => void;
  party: Party;
  extraLabel: string;
  /** Suppliers do not get the "Labels" tab. */
  supplier?: boolean;
}) {
  const tabs: [PartyTab, string][] = [
    ["general", "General"],
    ["details", "GST and credit"],
    ["addresses", `Addresses (${props.party.addresses.length})`],
    ["contacts", `Contacts (${props.party.contacts.length})`],
    ...(props.supplier ? ([["banks", `Bank Details (${(props.party.bank_accounts ?? []).length})`]] as [PartyTab, string][]) : []),
    ["documents", `Documents (${props.party.document_count ?? 0})`],
    ["products", `Products (${(props.party.products ?? []).length})`],
    ...(props.supplier ? [] : ([["labels", "Labels"]] as [PartyTab, string][])),
    ["extra", props.extraLabel],
  ];
  return (
    <div className="form-tabs" role="tablist">
      {tabs.map(([code, label]) => (
        <button
          key={code}
          type="button"
          role="tab"
          aria-selected={props.tab === code}
          className={props.tab === code ? "active" : ""}
          onClick={() => props.onTab(code)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** One section of the party details: a tab panel (hidden unless its tab shows) or, when the form
 * uses folding sections, the body of its fold. */
function PanelBox(props: {
  ctx: { tab: PartyTab; fold?: (code: PartyTab, body: ReactNode) => ReactNode };
  code: PartyTab;
  off?: boolean;
  children: ReactNode;
}) {
  const { tab, fold } = props.ctx;
  if (fold) return props.off ? null : <>{fold(props.code, <div data-tab={props.code}>{props.children}</div>)}</>;
  return (
    <div data-tab={props.code} hidden={tab !== props.code || props.off}>
      {props.children}
    </div>
  );
}

/** A customer's own rates for single items: they win over its price list. The same lines show on
 * each item, as "Customer Prices" (one set of data seen from both sides). Saved with the ledger. */
function PartyItemPrices(props: { party: Party; onChange: (p: Party) => void; canEdit: boolean; supplier: boolean }) {
  const { party, onChange, supplier } = props;
  useEffect(() => {
    if (party.item_prices !== undefined || !party.id) return;
    api<(PriceRow & { min_qty: string; rate: string })[]>(`v1/parties/${party.id}/item-prices/?side=${supplier ? "buying" : "selling"}`).then((rows) =>
      onChange({ ...party, item_prices: rows.map(rowFromServer) }),
    );
    // Load once per party; `party` changes as the form is edited.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [party.id]);
  const rows = party.item_prices ?? [];
  return (
    <Section title="Item Prices">
      <p className="small">
        This {supplier ? "supplier's" : "customer's"} own rate for an item. Where it has any price for an item, only
        those are used for it; the price list covers the other items. Rates are before GST.
      </p>
      <PriceTable
        rows={rows}
        onChange={(item_prices) => onChange({ ...party, item_prices })}
        by="item"
        readOnly={!props.canEdit}
        party={{ side: supplier ? "supplier" : "customer", products: (party.products ?? []).map((p) => p.item) }}
        asLines
        resetKey={party.id}
      />
    </Section>
  );
}

/**
 * Which rows of a list (addresses, contacts) are open for editing. Saved rows show as one
 * line with "Edit" (Sidharth, 2026-11-16); a row opened or newly added shows its fields
 * until "Done". Indexes shift down when a row is removed.
 */
function useOpenRows(resetKey: unknown) {
  const [open, setOpen] = useState<Set<number>>(new Set());
  useEffect(() => setOpen(new Set()), [resetKey]);
  return {
    isOpen: (i: number) => open.has(i),
    show: (i: number) => setOpen((o) => new Set(o).add(i)),
    hide: (i: number) =>
      setOpen((o) => {
        const n = new Set(o);
        n.delete(i);
        return n;
      }),
    removed: (i: number) =>
      setOpen((o) => new Set([...o].filter((j) => j !== i).map((j) => (j > i ? j - 1 : j)))),
  };
}

/** "Done" folds a row only when its required boxes are filled; otherwise it points to the first empty one. */
function foldIfFilled(button: HTMLElement, fold: () => void) {
  const empty = button.closest(".address-card")?.querySelector<HTMLInputElement>(":invalid");
  if (empty) empty.reportValidity();
  else fold();
}

type IfscFound = { ifsc: string; bank: string; branch: string; address: string };

/** "Bank Details" of a supplier (Sidharth, 2026-12-08, preview mockups/supplier-bank/3): one line per account
 * with Edit; the IFSC fills Bank and Branch (they cannot be typed) and the account number is typed twice. */
function BankAccounts(props: {
  value: PartyBankAccount[];
  onChange: (rows: PartyBankAccount[]) => void;
  partyName: string;
  resetKey: unknown;
  companyId: number;
  canEdit: boolean;
}) {
  const rows = props.value;
  const [checking, setChecking] = useState<number | null>(null);
  const [checkError, setCheckError] = useState<Record<number, string>>({});
  // A changed number or IFSC is a new account: not verified, not saved.
  const unverify = (r: PartyBankAccount): Partial<PartyBankAccount> =>
    r.verified_at
      ? { id: undefined, verify_token: undefined, verified_at: null, name_differs: false, holder_name: r.typed_name || props.partyName }
      : { id: undefined };
  // "Verify Account" shows as soon as the IFSC has found its bank and the number is typed (Sidharth, 2026-12-13).
  const canCheck = (r: PartyBankAccount, i: number) =>
    props.canEdit && !!r.bank_name && r.account_number.length >= 6 && (confirm[i] === undefined || confirm[i] === r.account_number);
  const verify = (i: number) => {
    const r = rows[i];
    setChecking(i);
    setCheckError((e) => ({ ...e, [i]: "" }));
    const typed = r.holder_name || props.partyName;
    (r.id
      ? api<PartyBankAccount>(`v1/companies/${props.companyId}/bank-accounts/${r.id}/verify/`, {}, "POST")
      : api<PartyBankAccount>(
          `v1/companies/${props.companyId}/bank-accounts/verify/`,
          { ifsc: r.ifsc, account_number: r.account_number, party_name: props.partyName },
          "POST",
        ).then((done) => ({ ...done, typed_name: typed }))
    ).then(
      (done) => {
        setChecking(null);
        props.onChange(rows.map((x, j) => (j === i ? { ...x, ...done } : x)));
      },
      (e: ApiError) => {
        setChecking(null);
        setCheckError((x) => ({ ...x, [i]: e.message }));
      },
    );
  };
  const open = useOpenRows(props.resetKey);
  // What was typed in "Confirm Account Number", per open row (never saved).
  const [confirm, setConfirm] = useState<Record<number, string>>({});
  const [ifscNote, setIfscNote] = useState<Record<number, string>>({});
  const setRow = (i: number, change: Partial<PartyBankAccount>) =>
    props.onChange(rows.map((r, j) => (j === i ? { ...r, ...change } : change.is_main ? { ...r, is_main: false } : r)));
  const lookUp = (i: number, code: string) => {
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(code)) {
      setIfscNote((n) => ({ ...n, [i]: code.length >= 11 ? "An IFSC is 11 characters like HDFC0001234." : "" }));
      return;
    }
    setIfscNote((n) => ({ ...n, [i]: "Looking up…" }));
    api<IfscFound>(`v1/ifsc/${code}/`).then(
      (found) => {
        setIfscNote((n) => ({ ...n, [i]: "" }));
        props.onChange(rows.map((r, j) => (j === i ? { ...r, ifsc: code, bank_name: found.bank, branch: found.branch } : r)));
      },
      (e: ApiError) => {
        setIfscNote((n) => ({ ...n, [i]: e.message }));
        props.onChange(rows.map((r, j) => (j === i ? { ...r, ifsc: code, bank_name: "", branch: "" } : r)));
      },
    );
  };
  const done = (button: HTMLElement, i: number) => {
    const r = rows[i];
    if (confirm[i] !== undefined && confirm[i] !== r.account_number) {
      const box = button.closest(".address-card")?.querySelector<HTMLInputElement>("input[name=confirm-account]");
      box?.setCustomValidity("The two account numbers differ.");
      box?.reportValidity();
      return;
    }
    if (!r.bank_name) {
      setIfscNote((n) => ({ ...n, [i]: n[i] || "Enter an IFSC that a bank branch has." }));
      return;
    }
    foldIfFilled(button, () => open.hide(i));
  };
  return (
    <>
      {rows.length === 0 && <p className="small">No bank account yet. Party Verification lists suppliers without one, and its mail asks for it.</p>}
      {rows.length > 0 && (
        <table className="row-list">
          <thead>
            <tr>
              <th>Main</th>
              <th>Account Holder Name</th>
              <th>Bank</th>
              <th>Account Number</th>
              <th>IFSC</th>
              <th>Branch</th>
              <th>Check</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) =>
              !open.isOpen(i) ? (
                <tr key={i}>
                  <td>{r.is_main && <span className="tag">Main</span>}</td>
                  <td>{r.holder_name || props.partyName}</td>
                  <td>{r.bank_name}</td>
                  <td>{r.account_number}</td>
                  <td>{r.ifsc}</td>
                  <td>{r.branch}</td>
                  <td>
                    {r.verified_at ? (
                      <>
                        <span className="pill on">✓ Verified {new Date(r.verified_at).toLocaleDateString("en-IN", { day: "2-digit", month: "2-digit" })}</span>
                        {r.name_differs && (
                          <div>
                            <span className="pill warn">Name differs</span>
                          </div>
                        )}
                        {r.typed_name && r.typed_name !== r.holder_name && <div className="small">Was typed: {r.typed_name}</div>}
                      </>
                    ) : canCheck(r, i) ? (
                      <button type="button" className="link" disabled={checking !== null} onClick={() => verify(i)}>
                        {checking === i ? "Checking…" : "Verify Account"}
                      </button>
                    ) : (
                      <span className="small">Not checked</span>
                    )}
                    {r.verify_token && <div className="small">Save to keep the check</div>}
                    {checkError[i] && <div className="small error">{checkError[i]}</div>}
                  </td>
                  <td className="row-edit">
                    <button type="button" className="link" onClick={() => { setConfirm((c) => ({ ...c, [i]: r.account_number })); open.show(i); }}>
                      Edit
                    </button>
                  </td>
                </tr>
              ) : (
                <tr key={i}>
                  <td colSpan={8} className="row-open">
                    <div className="address-card lf-card">
                      <Fields>
                        <Field
                          name="Account Holder"
                          note={
                            <span className="small">
                              {r.verified_at ? "The name at the bank, from \"Verify Account\"" : "Typed until \"Verify Account\"; then the name at the bank, locked"}
                            </span>
                          }
                        >
                          <input
                            value={r.holder_name}
                            placeholder={props.partyName}
                            disabled={!!r.verified_at}
                            onChange={(e) => setRow(i, { holder_name: e.target.value })}
                          />
                        </Field>
                        <Field name="Account Number" required>
                          <input required value={r.account_number} onChange={(e) => setRow(i, { ...unverify(r), account_number: e.target.value.replace(/\s/g, "") })} />
                        </Field>
                        <Field name="Confirm Account Number" required>
                          <input
                            name="confirm-account"
                            required
                            value={confirm[i] ?? ""}
                            onPaste={(e) => e.preventDefault()}
                            onChange={(e) => {
                              e.target.setCustomValidity("");
                              setConfirm((c) => ({ ...c, [i]: e.target.value.replace(/\s/g, "") }));
                            }}
                          />
                        </Field>
                        <Field
                          name="IFSC"
                          required
                          short
                          hint="Bank and branch fill from the IFSC."
                          note={ifscNote[i] && <span className={ifscNote[i] !== "Looking up…" ? "small error" : "small"}>{ifscNote[i]}</span>}
                        >
                          <input
                            required
                            value={r.ifsc}
                            maxLength={11}
                            placeholder="e.g. HDFC0001234"
                            onChange={(e) => {
                              const code = e.target.value.toUpperCase().replace(/\s/g, "");
                              setRow(i, { ...unverify(r), ifsc: code, bank_name: "", branch: "" });
                              if (code.length === 11) lookUp(i, code);
                              else setIfscNote((n) => ({ ...n, [i]: "" }));
                            }}
                          />
                        </Field>
                        <Field name="Bank">
                          <input value={r.bank_name} disabled placeholder="From the IFSC" />
                        </Field>
                        <Field name="Branch">
                          <input value={r.branch} disabled placeholder="From the IFSC" />
                        </Field>
                      </Fields>
                      <div className="address-flags">
                        <label className="check">
                          <input type="checkbox" checked={r.is_main} onChange={(e) => setRow(i, { is_main: e.target.checked })} />
                          Main
                        </label>
                        {/* "Verify Account" here too, not only on the folded line (Sidharth, 2026-12-13). */}
                        {r.verified_at ? (
                          <>
                            <span className="pill on">
                              ✓ Verified {new Date(r.verified_at).toLocaleDateString("en-IN", { day: "2-digit", month: "2-digit" })}
                            </span>
                            {r.name_differs && <span className="pill warn">Name differs</span>}
                            {r.verify_token && <span className="small">Save to keep the check</span>}
                          </>
                        ) : canCheck(r, i) ? (
                          <button type="button" className="link" disabled={checking !== null} onClick={() => verify(i)}>
                            {checking === i ? "Checking…" : "Verify Account"}
                          </button>
                        ) : (
                          <span className="small">Fill IFSC and account number to verify</span>
                        )}
                        {checkError[i] && <span className="small error">{checkError[i]}</span>}
                        <button
                          type="button"
                          className="link danger"
                          onClick={() => {
                            props.onChange(rows.filter((_, j) => j !== i));
                            open.removed(i);
                            setConfirm({});
                          }}
                        >
                          Remove
                        </button>
                        <button type="button" onClick={(e) => done(e.currentTarget, i)}>
                          Done
                        </button>
                      </div>
                    </div>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
      <button
        type="button"
        className="link"
        onClick={() => {
          open.show(rows.length);
          props.onChange([...rows, { holder_name: props.partyName, account_number: "", ifsc: "", bank_name: "", branch: "", is_main: rows.length === 0 }]);
        }}
      >
        + Add Bank Account
      </button>
    </>
  );
}

/** The "Party details" part of the ledger form. */
export function PartyFields({
  value: p,
  onChange,
  supplier,
  extraTab,
  tab,
  fold,
  canEdit,
  owner,
  companyId,
  alsoIn,
  onAlsoIn,
  onName,
}: {
  value: Party;
  /** Only an Owner changes Supplier › Quality. */
  owner?: boolean;
  /** The registered name found by "Fetch" or "Search LEI register", to offer as the ledger's name. */
  onName?: (name: string) => void;
  /** A supplier has a purchaser where a customer has a salesman. */
  supplier: boolean;
  companyId: number;
  /** Other companies to add this party's ledger to on Save. */
  alsoIn: number[];
  onAlsoIn: (ids: number[]) => void;
  onChange: (p: Party) => void;
  /** The tab being shown; the strip itself is PartyTabBar, at the top of the form. */
  tab: PartyTab;
  /** Folding sections instead of tabs (Sidharth, 2026-11-14): wraps each section in its fold. */
  fold?: (code: PartyTab, body: ReactNode) => ReactNode;
  /** Whether the person may add and change documents. */
  canEdit?: boolean;
  /** The content of the "Opening balance" tab, from the ledger form. */
  extraTab?: { label: string; content: ReactNode };
}) {
  const states = useStates();
  const { terms, refresh: refreshTerms } = useCreditTerms();
  const newTerm = creatable("credit_term", "credit-terms", refreshTerms);
  const { lists: priceLists, refresh: refreshLists } = usePriceLists();
  const newList = creatable("price_list", "price-lists", refreshLists);
  const { sets: termsSets, refresh: refreshTermsSets } = useTermsSets();
  const newTermsSet = creatable("terms", "terms", refreshTermsSets);
  const ownTerms = (supplier ? p.purchase_terms : p.sales_terms) ?? null;
  const [companies, setCompanies] = useState<Company[]>([]);
  useEffect(() => {
    api<Company[]>("v1/companies/").then(setCompanies);
  }, []);
  const linked = new Set([companyId, ...(p.companies ?? []).map((c) => c.id)]);
  const term = terms.find((t) => t.id === p.credit_term);
  // From Masters > People: those ticked for this side, and not disabled.
  // A customer's usual transporter (when the company has Sales) or a supplier's (when it
  // has Purchase): one of this company's own. A supplier with none sends the goods itself.
  const modules = companies.find((c) => c.id === companyId)?.modules ?? [];
  const hasTransport = modules.includes(supplier ? "purchase" : "sales");
  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  // They come from the server as the person types (usePeopleSearch), never all at once.
  const { people, onType: findPeople } = usePeopleSearch(supplier ? "purchaser" : "salesman", [p.salesman], visits);
  // A person made with 'Create "…"' is fetched by id once picked.
  const newPerson = creatable("sales_person", "sales-people", () => Promise.resolve(), `as=${supplier ? "purchaser" : "salesman"}`);
  // Those too come from the server as the person types (useTransporterSearch).
  const { transporters, onType: findTransporters } = useTransporterSearch(hasTransport ? companyId : null, [p.preferred_transporter], visits);
  const newTransporter = creatable("courier_account", `companies/${companyId}/couriers`, () => Promise.resolve());
  const set = (change: Partial<Party>) => onChange({ ...p, ...change });
  const { lists: checkLists } = useCheckLists();
  const ctx = { tab, fold };
  const overseas = p.gst_type === "overseas";
  const registered = REGISTERED.includes(p.gst_type);
  const setAddress = (i: number, change: Partial<PartyAddress>) =>
    set({
      addresses: p.addresses.map((a, j) => {
        if (j === i) return { ...a, ...change };
        // Only one default billing and one default shipping address.
        const off: Partial<PartyAddress> = {};
        if (change.is_billing) off.is_billing = false;
        if (change.is_shipping) off.is_shipping = false;
        if (change.is_notify) off.is_notify = false;
        return { ...a, ...off };
      }),
    });
  const openAddress = useOpenRows(p.id);
  // A blank address, open for typing: "+ Add address", and "Done & New" on the one just typed.
  const addAddress = () => {
    openAddress.show(p.addresses.length);
    set({
      addresses: [
        ...p.addresses,
        {
          ...blankAddress(p.state_code),
          country: overseas ? p.country : "India",
          is_billing: p.addresses.length === 0,
          is_shipping: p.addresses.length === 0,
        },
      ],
    });
  };
  const openContact = useOpenRows(p.id);
  const setContact = (i: number, change: Partial<PartyContact>) =>
    set({
      contacts: p.contacts.map((c, j) =>
        j === i ? { ...c, ...change } : change.is_primary ? { ...c, is_primary: false } : c,
      ),
    });
  return (
    <div hidden={fold ? false : tab === "general"} style={fold ? { display: "contents" } : undefined}>
      <PanelBox ctx={ctx} code="details">
      <InUseNote lock={p.lock}>The locked fields cannot be changed. Everything else stays open.</InUseNote>
      <p className="note">
        GST details, addresses, contacts and credit terms are shared by all group companies. The{" "}
        {supplier ? "purchaser" : "salesman"}, credit limit, balance and bills are this company's own.
      </p>
      {companies.length > 1 && (
        <div className="company-ticks">
          <span className="small">Companies that deal with this party</span>
          {companies.map((c) => (
            <label key={c.id} className="check">
              <input
                type="checkbox"
                disabled={linked.has(c.id)}
                checked={linked.has(c.id) || alsoIn.includes(c.id)}
                onChange={(e) => onAlsoIn(e.target.checked ? [...alsoIn, c.id] : alsoIn.filter((x) => x !== c.id))}
              />
              {c.name}
            </label>
          ))}
        </div>
      )}
      {/* One row of titled boxes on the form's three columns (Sidharth, 2026-12-22, mockups/form-layout/5). */}
      <FieldBoxes>
        <Section title="GST">
          <Fields one>
            <Field name="GST Type">
              <Locked on={isLocked(p.lock, "gst_type")}>
                <Combobox
                  value={p.gst_type}
                  options={GST_TYPES.map(([value, label]) => ({ value, label }))}
                  onChange={(t) => {
                    set({
                      gst_type: t,
                      ...(REGISTERED.includes(t) ? {} : { gstin: "" }),
                      ...(t === "overseas" ? { state_code: "", country: p.country === "India" ? "" : p.country } : {}),
                      ...(t !== "overseas" && p.gst_type === "overseas" ? { country: "India" } : {}),
                    });
                  }}
                />
              </Locked>
            </Field>
            {overseas ? (
              <>
                <Field name="Country">
                  <CountryPicker required value={p.country} onChange={(country) => set({ country })} />
                </Field>
                <ForeignTaxField party={p} onChange={onChange} onName={onName} />
              </>
            ) : (
              <>
                <Field name="State" hint="Decides the place of supply.">
                  <Locked on={isLocked(p.lock, "state_code")}>
                    <StateSelect states={states} value={p.state_code} onChange={(code) => set({ state_code: code })} />
                  </Locked>
                </Field>
                <Field name="PAN" short>
                  <Locked on={isLocked(p.lock, "pan")}>
                    <input value={p.pan} maxLength={10} onChange={(e) => set({ pan: e.target.value.toUpperCase() })} />
                  </Locked>
                </Field>
                <Field name="TAN" short hint={supplier ? "The supplier's TAN, if it has one." : "Only if the customer deducts TDS."}>
                  <input value={p.tan ?? ""} maxLength={10} onChange={(e) => set({ tan: e.target.value.toUpperCase() })} />
                </Field>
              </>
            )}
            {supplier && (
              <label className="check">
                <input type="checkbox" checked={!!p.forward_charge} onChange={(e) => set({ forward_charge: e.target.checked })} />
                Charges GST On His Own Bill (Forward Charge)
                <Hint>Tick only for a goods transport agency that charges GST itself (12% or 18%). Its bills are then normal bills, not reverse charge.</Hint>
              </label>
            )}
          </Fields>
        </Section>
        <Section title="Credit">
          <Fields one>
            <Field name="Credit Limit (₹)" hint="Blank = no limit">
              <input
                className="num"
                inputMode="decimal"
                value={Number(p.credit_limit) ? p.credit_limit : ""}
                onChange={(e) => set({ credit_limit: e.target.value })}
              />
            </Field>
            {!supplier && (
              <Field name="Minimum Order Value (₹)" hint="Before GST. Blank = no minimum. A Sales Order below it is put On Hold.">
                <input
                  className="num"
                  inputMode="decimal"
                  value={Number(p.min_order_value) ? p.min_order_value : ""}
                  onChange={(e) => set({ min_order_value: e.target.value })}
                />
              </Field>
            )}
            {!supplier && (
              <Field
                name="Invoice Discount (%)"
                short
                hint={'Taken off the items before GST on every Sales Order and Sales Invoice; not off charges or items ticked "No Invoice Discount". Blank = none.'}
              >
                <input
                  className="num"
                  inputMode="decimal"
                  value={Number(p.invoice_discount_pct) ? p.invoice_discount_pct : ""}
                  onChange={(e) => set({ invoice_discount_pct: e.target.value })}
                />
              </Field>
            )}
            <Field name="Credit Terms" required={!supplier} note={term && <span className="small">{term.summary}</span>}>
              <Combobox
                value={p.credit_term === null ? "" : String(p.credit_term)}
                empty="None"
                options={terms
                  .filter((t) => t.is_active || t.id === p.credit_term)
                  .map((t) => ({ value: String(t.id), label: t.name }))}
                onChange={(v) => set({ credit_term: v ? Number(v) : null })}
                create={newTerm}
              />
            </Field>
          </Fields>
        </Section>
        <Section title={supplier ? "Prices, Purchaser And Transport" : "Prices, Salesman And Transport"}>
          <Fields one>
            <Field
              name="Price List"
              hint={`${supplier ? "The rates this supplier sells to you at" : "The rates this customer is sold at"}. Its own Item Prices win.`}
            >
              <Combobox
                value={(supplier ? p.buying_price_list : p.price_list) ? String(supplier ? p.buying_price_list : p.price_list) : ""}
                empty="None"
                options={priceLists
                  .filter(
                    (l) =>
                      l.kind === (supplier ? "buying" : "selling") &&
                      (l.is_active || l.id === (supplier ? p.buying_price_list : p.price_list)),
                  )
                  .map((l) => ({ value: String(l.id), label: l.name }))}
                onChange={(v) => set(supplier ? { buying_price_list: v ? Number(v) : null } : { price_list: v ? Number(v) : null })}
                create={newList}
              />
            </Field>
            <Field
              name="Terms And Conditions"
              hint={`Printed on ${supplier ? "purchase orders" : "sales documents"} to this ${supplier ? "supplier" : "customer"}; empty uses the company's default.`}
            >
              <Combobox
                value={ownTerms ? String(ownTerms) : ""}
                empty="Company default"
                options={termsSets
                  .filter((t) => t.kind === (supplier ? "purchase" : "sales") && (t.is_active || t.id === ownTerms))
                  .map((t) => ({ value: String(t.id), label: t.name }))}
                onChange={(v) => set(supplier ? { purchase_terms: v ? Number(v) : null } : { sales_terms: v ? Number(v) : null })}
                create={newTermsSet}
              />
            </Field>
            <Field name={supplier ? "Purchaser" : "Salesman"} required={!supplier}>
              <Combobox
                value={p.salesman === null ? "" : String(p.salesman)}
                empty="None"
                options={people
                  .filter((x) => x.is_active || x.id === p.salesman)
                  .map((x) => ({ value: String(x.id), label: x.is_active ? x.name : `${x.name} (disabled)` }))}
                onChange={(v) => set({ salesman: v ? Number(v) : null })}
                onType={findPeople}
                create={newPerson}
              />
            </Field>
            {hasTransport && (
              <Field name="Preferred Transporter">
                <Combobox
                  value={p.preferred_transporter == null ? "" : String(p.preferred_transporter)}
                  empty={supplier ? "By Supplier" : "None"}
                  options={transporters
                    .filter((t) => t.is_active || t.id === p.preferred_transporter)
                    .map((t) => ({ value: String(t.id), label: t.is_active ? t.name : `${t.name} (disabled)` }))}
                  onChange={(v) => set({ preferred_transporter: v ? Number(v) : null })}
                  onType={findTransporters}
                  create={newTransporter}
                />
              </Field>
            )}
            {supplier ? (
              <label className="check">
                <input type="checkbox" checked={!!p.no_auto_reminders} onChange={(e) => set({ no_auto_reminders: e.target.checked })} />
                No Automatic Reminders
                <Hint>This company's automatic reminders (Masters › Reminder schedule) leave this supplier out.</Hint>
              </label>
            ) : (
              <label className="check">
                <input type="checkbox" checked={!!p.no_auto_reminders} onChange={(e) => set({ no_auto_reminders: e.target.checked })} />
                No Automatic Collection Mails
                <Hint>The Collection Agent (Masters › Collection schedule) sends this customer no payment reminders from this company.</Hint>
              </label>
            )}
          </Fields>
        </Section>
        {supplier && (
          <Section title="TDS">
            <Fields one>
              <Field name="Deductee Type" hint="Sets the TDS rate; no PAN means the higher rate.">
                <Combobox
                  value={p.deductee_type ?? ""}
                  empty={`From the PAN${panType(p.pan) ? `: ${panType(p.pan)}` : ""}`}
                  options={DEDUCTEE_TYPES}
                  onChange={(v) => set({ deductee_type: v })}
                />
              </Field>
              <label className="check">
                <input
                  type="checkbox"
                  checked={!!p.transporter_declaration}
                  onChange={(e) => set({ transporter_declaration: e.target.checked })}
                />
                Transporter Declaration
                <Hint>
                  Tick for a transporter who owns 10 or fewer goods carriages and has given the declaration with its PAN. Its bills
                  under 194C then have no TDS; the TDS return shows code "T". Keep the declaration in "Documents".
                </Hint>
              </label>
            </Fields>
          </Section>
        )}
        {supplier && (
          <Section title="Quality">
            <Fields one>
              <Field
                name="Extra Checks"
                hint={'Added to every item ticked "Quality Check on Receipt" from this supplier, e.g. a new supplier on trial. Only an Owner changes it.'}
              >
                {owner ? (
                  <Combobox
                    value={p.qc_extra_checks ? String(p.qc_extra_checks) : ""}
                    empty="None"
                    options={checkListOptions(checkLists, p.qc_extra_checks ? String(p.qc_extra_checks) : "")}
                    onChange={(v) => set({ qc_extra_checks: v ? Number(v) : null, ...(v ? {} : { qc_extra_until: null }) })}
                  />
                ) : (
                  <input readOnly value={p.qc_extra_checks_name || "None"} />
                )}
              </Field>
              {!!p.qc_extra_checks && (
                <Field name="Until" short hint="Optional: the extra checks stop after this date.">
                  <input type="date" readOnly={!owner} value={p.qc_extra_until ?? ""} onChange={(e) => set({ qc_extra_until: e.target.value || null })} />
                </Field>
              )}
            </Fields>
          </Section>
        )}
        {supplier && (
          <Section title="Exports">
            <Fields one>
              <label className="check">
                <input type="checkbox" checked={!!p.customs_agent} onChange={(e) => set({ customs_agent: e.target.checked })} />
                Customs Agent (CHA)
                <Hint>Files our shipping bills; offered as the customs agent on export invoices.</Hint>
              </label>
              <label className="check">
                <input type="checkbox" checked={!!p.freight_forwarder} onChange={(e) => set({ freight_forwarder: e.target.checked })} />
                Freight Forwarder
                <Hint>Books the ship or flight; offered as the forwarder on export invoices.</Hint>
              </label>
            </Fields>
          </Section>
        )}
      </FieldBoxes>
      {overseas && !supplier && <ExportBox party={p} onChange={set} notify={p.addresses.find((a) => a.is_notify)} />}
      {supplier && <TdsCertificates partyId={p.id} companyId={companyId} pan={p.pan} />}
      </PanelBox>

      <PanelBox ctx={ctx} code="addresses">
      {p.addresses.length === 0 && <p className="small">No addresses yet.</p>}
      {p.addresses.length > 0 && (
        <table className="row-list">
          <thead>
            <tr>
              <th>Name</th>
              <th>Address</th>
              <th>State</th>
              {registered && <th>GSTIN</th>}
              <th>Default For</th>
              <th />
            </tr>
          </thead>
          <tbody>
          {p.addresses.map((a, i) =>
            !openAddress.isOpen(i) ? (
              <tr key={i}>
                <td>{a.label}</td>
                <td>
                  {[a.address.replace(/\s*\n\s*/g, ", "), a.city, a.pincode, overseas ? a.country : ""]
                    .filter(Boolean)
                    .join(", ")}
                </td>
                <td>{states.find((st) => st.code === a.state_code)?.name ?? ""}</td>
                {registered && <td>{a.gstin}</td>}
                <td>
                  {a.is_billing && <span className="tag">Billing</span>}
                  {a.is_shipping && <span className="tag">Shipping</span>}
                  {a.is_notify && <span className="tag">Notify</span>}
                </td>
                <td className="row-edit">
                  <button type="button" className="link" onClick={() => openAddress.show(i)}>
                    Edit
                  </button>
                </td>
              </tr>
            ) : (
            <tr key={i}>
            <td colSpan={registered ? 6 : 5} className="row-open">
            <div className="address-card lf-card">
              {/* Name, Address and PIN on the left two columns; GSTIN, City, State and the default ticks on the
                  right (Sidharth, 2026-12-22, mockups/form-layout/5). */}
              <Fields>
                <Field name="Name" required span={2}>
                  <input
                    required
                    value={a.label}
                    placeholder="e.g. Head office, Bhiwandi godown"
                    onChange={(e) => setAddress(i, { label: e.target.value })}
                  />
                </Field>
                {overseas ? (
                  <Field name="Country" place="right">
                    <CountryPicker value={a.country} onChange={(country) => setAddress(i, { country })} />
                  </Field>
                ) : registered ? (
                  <Field name="GSTIN Here" place="right" hint="Only if this address has a GSTIN of its own.">
                    <AddressGstin
                      value={a.gstin}
                      onChange={(gstin) => setAddress(i, { gstin })}
                      onFound={(change) => setAddress(i, change)}
                    />
                  </Field>
                ) : null}
                <Field name="Address" required span={2} top place="left">
                  <textarea
                    required
                    rows={Math.max(3, a.address.split("\n").length)}
                    value={a.address}
                    onChange={(e) => setAddress(i, { address: e.target.value })}
                  />
                </Field>
                <FieldStack place="right">
                  {overseas ? (
                    <>
                      <Field name="City">
                        <input value={a.city} onChange={(e) => setAddress(i, { city: e.target.value })} />
                      </Field>
                      <Field name="Postal Code" short>
                        <input value={a.pincode} onChange={(e) => setAddress(i, { pincode: e.target.value })} />
                      </Field>
                    </>
                  ) : (
                    <>
                      <Field name="City">
                        <input readOnly tabIndex={-1} value={a.city} placeholder="From the PIN code" />
                      </Field>
                      <Field name="State">
                        <input
                          readOnly
                          tabIndex={-1}
                          value={states.find((st) => st.code === a.state_code)?.name ?? ""}
                          placeholder="From the PIN code"
                        />
                      </Field>
                    </>
                  )}
                </FieldStack>
                {!overseas && (
                  <Field name="PIN Code" required top place="left">
                    <PinPicker
                      value={a.pincode}
                      onPick={(r) => setAddress(i, { pincode: r.pin, city: r.city, state_code: r.state_code || a.state_code })}
                    />
                  </Field>
                )}
                <div className="lf lf-ticks lf-right">
                  <span className="lf-name">Default For</span>
                  <span className="lf-box">
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={a.is_billing}
                        onChange={(e) => setAddress(i, { is_billing: e.target.checked })}
                      />
                      Billing
                    </label>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={a.is_shipping}
                        onChange={(e) => setAddress(i, { is_shipping: e.target.checked })}
                      />
                      Shipping
                    </label>
                    {overseas && (
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={!!a.is_notify}
                          onChange={(e) => setAddress(i, { is_notify: e.target.checked })}
                        />
                        Notify
                      </label>
                    )}
                  </span>
                </div>
              </Fields>
              <div className="address-flags lf-actions">
                <button
                  type="button"
                  className="link danger"
                  onClick={() => {
                    set({ addresses: p.addresses.filter((_, j) => j !== i) });
                    openAddress.removed(i);
                  }}
                >
                  Remove
                </button>
                <button type="button" onClick={(e) => foldIfFilled(e.currentTarget, () => openAddress.hide(i))}>
                  Done
                </button>
                {i === p.addresses.length - 1 && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={(e) =>
                      foldIfFilled(e.currentTarget, () => {
                        openAddress.hide(i);
                        addAddress();
                      })
                    }
                  >
                    Done &amp; New
                  </button>
                )}
              </div>
            </div>
            </td>
            </tr>
            ),
          )}
          </tbody>
        </table>
      )}
      <button
        type="button"
        className="link"
        onClick={addAddress}
      >
        + Add address
      </button>
      </PanelBox>

      <PanelBox ctx={ctx} code="labels" off={supplier}>
        <Section>
          <p className="small">
            The label format for each item this customer buys will be set here: one format for
            a customer and one item, another for the same customer and another item. When labels are printed for a
            despatch, MyERP will use the format set here, otherwise the customer's default format, otherwise the item's
            default format. This tab is a placeholder until the sales and despatch screens are built.
          </p>
        </Section>
      </PanelBox>

      <PanelBox ctx={ctx} code="documents">
        <PartyDocuments
          partyId={p.id}
          canEdit={canEdit ?? true}
          onCount={(n) => {
            if (n !== (p.document_count ?? 0)) set({ document_count: n });
          }}
        />
      </PanelBox>

      <PanelBox ctx={ctx} code="products">
        <PartyProducts
          value={p.products ?? []}
          onChange={(products) => set({ products })}
          supplier={supplier}
          canEdit={canEdit ?? true}
          partyName={p.name}
        />
      </PanelBox>

      <PanelBox ctx={ctx} code="prices">
        <PartyItemPrices party={p} onChange={onChange} canEdit={canEdit ?? true} supplier={supplier} />
      </PanelBox>

      <PanelBox ctx={ctx} code="contacts">
      {p.contacts.length === 0 && <p className="small">No contacts yet.</p>}
      {p.contacts.length > 0 && (
        <table className="row-list">
          <thead>
            <tr>
              <th>Name</th>
              <th>Designation</th>
              <th>Phone</th>
              <th>Email</th>
              <th>Type</th>
              <th>Also Contact For</th>
              <th />
            </tr>
          </thead>
          <tbody>
          {p.contacts.map((c, i) =>
            !openContact.isOpen(i) ? (
              <tr key={i}>
                <td>{c.name}</td>
                <td>{c.designation}</td>
                <td>{c.phone}</td>
                <td>{c.email}</td>
                <td>
                  {c.is_primary && <span className="tag">Main</span>}
                  {c.kinds.map((k) => (
                    <span className="tag" key={k}>
                      {kindLabel(k)}
                    </span>
                  ))}
                </td>
                <td>
                  {(c.shared_with ?? []).length > 0 ? (
                    c.shared_with!.map((n) => (
                      <span className="tag" key={n}>
                        {n}
                      </span>
                    ))
                  ) : (
                    <span className="small">Only this party</span>
                  )}
                </td>
                <td className="row-edit">
                  <button type="button" className="link" onClick={() => openContact.show(i)}>
                    Edit
                  </button>
                </td>
              </tr>
            ) : (
            <tr key={i}>
            <td colSpan={7} className="row-open">
            <div className="address-card lf-card">
              {(c.shared_with ?? []).length > 0 && (
                <p className="note">
                  <strong>{c.name}</strong> is one person shared by {c.shared_with!.length + 1} parties (also{" "}
                  {c.shared_with!.join(", ")}). Name, phone and email changed here change on all of them. Designation
                  and Contact Type are for this party only.
                </p>
              )}
              <Fields>
                <Field name="Name" required>
                  <input required value={c.name} onChange={(e) => setContact(i, { name: e.target.value })} />
                </Field>
                <Field name="Designation Here">
                  <input
                    value={c.designation}
                    placeholder="e.g. Purchase manager, Accounts"
                    onChange={(e) => setContact(i, { designation: e.target.value })}
                  />
                </Field>
                <Field name="Phone">
                  <input value={c.phone} onChange={(e) => setContact(i, { phone: e.target.value })} />
                </Field>
                <Field name="Email">
                  <input type="email" value={c.email} onChange={(e) => setContact(i, { email: e.target.value })} />
                </Field>
                <div className="lf lf-ticks lf-span2">
                  <span className="lf-name">Contact Type Here</span>
                  <span className="lf-box">
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={c.is_primary}
                        onChange={(e) => setContact(i, { is_primary: e.target.checked })}
                      />
                      Main
                    </label>
                    {CONTACT_KINDS.map(([code, label]) => (
                      <label className="check" key={code}>
                        <input
                          type="checkbox"
                          checked={c.kinds.includes(code)}
                          onChange={(e) =>
                            setContact(i, {
                              kinds: e.target.checked ? [...c.kinds, code] : c.kinds.filter((k) => k !== code),
                            })
                          }
                        />
                        {label}
                      </label>
                    ))}
                  </span>
                </div>
              </Fields>
              <div className="address-flags lf-actions">
                {c.contact ? (
                  <button type="button" className="link" onClick={() => openNewTab(`#/contacts?form=${c.contact}`)}>
                    Open Contact
                  </button>
                ) : null}
                <button
                  type="button"
                  className="link danger"
                  onClick={() => {
                    set({ contacts: p.contacts.filter((_, j) => j !== i) });
                    openContact.removed(i);
                  }}
                >
                  Remove From This Party
                </button>
                <button type="button" onClick={(e) => foldIfFilled(e.currentTarget, () => openContact.hide(i))}>
                  Done
                </button>
              </div>
            </div>
            </td>
            </tr>
            ),
          )}
          </tbody>
        </table>
      )}
      <AddContact
        taken={p.contacts.map((c) => c.contact ?? 0)}
        onAdd={(row, open) => {
          if (open) openContact.show(p.contacts.length);
          set({ contacts: [...p.contacts, { ...row, is_primary: p.contacts.length === 0 }] });
        }}
      />
      </PanelBox>
      <PanelBox ctx={ctx} code="banks" off={!supplier}>
        <BankAccounts
          value={p.bank_accounts ?? []}
          onChange={(bank_accounts) => set({ bank_accounts })}
          partyName={p.name ?? ""}
          resetKey={p.id}
          companyId={companyId}
          canEdit={canEdit ?? true}
        />
      </PanelBox>
      {extraTab && (
        <PanelBox ctx={ctx} code="extra">
          {extraTab.content}
        </PanelBox>
      )}
    </div>
  );
}

/** Party details in the ledger side panel. */
export function PartySummary({ party: p, states, supplier }: { party: Party; states?: State[]; supplier?: boolean }) {
  const declarations = useDeclarations();
  const gstType = GST_TYPES.find(([code]) => code === p.gst_type)?.[1] ?? p.gst_type;
  const stateName = (code: string) => states?.find((s) => s.code === code)?.name ?? code;
  const place = p.gst_type === "overseas" ? p.country : stateName(p.state_code);
  const gstRows: [string, string][] = [
    supplier ? ["Vendor Number", p.vendor_number] : ["Customer Number", p.customer_number],
    ["GST", p.gstin ? `${gstType} · ${p.gstin}` : gstType],
    ["State / Country", place],
    ["PAN", p.pan],
  ];
  const creditRows: [string, string][] = [
    ["Credit Limit", Number(p.credit_limit) ? `₹ ${money(p.credit_limit)}` : "No limit"],
    ...(supplier ? [] : ([["Minimum Order Value", Number(p.min_order_value) ? `₹ ${money(p.min_order_value ?? 0)}` : "No minimum"]] as [string, string][])),
    ...(supplier ? [] : ([["Invoice Discount", Number(p.invoice_discount_pct) ? `${Number(p.invoice_discount_pct)}%` : "None"]] as [string, string][])),
    ["Credit Terms", p.credit_term_name ?? ""],
    ["Price List", (supplier ? p.buying_price_list_name : p.price_list_name) ?? ""],
    ["Terms and Conditions", (supplier ? p.purchase_terms_name : p.sales_terms_name) || "Company default"],
    [supplier ? "Purchaser" : "Salesman", p.salesman_name ?? ""],
    ...(supplier
      ? ([
          ["Deductee Type", DEDUCTEE_TYPES.find((t) => t.value === p.deductee_type)?.label ?? `From the PAN${panType(p.pan) ? `: ${panType(p.pan)}` : ""}`],
          ...(p.transporter_declaration ? ([["Transporter Declaration", "Given: no TDS under 194C"]] as [string, string][]) : []),
          ...(p.forward_charge ? ([["Reverse Charge", "Charges GST on his own bill (forward charge)"]] as [string, string][]) : []),
          ...(p.customs_agent || p.freight_forwarder
            ? ([["Exports", [p.customs_agent && "Customs agent", p.freight_forwarder && "Freight forwarder"].filter(Boolean).join(", ")]] as [string, string][])
            : []),
        ] as [string, string][])
      : []),
    ...(p.preferred_transporter_name ? ([["Preferred Transporter", p.preferred_transporter_name]] as [string, string][]) : []),
    ...(p.no_auto_reminders ? ([[supplier ? "Automatic Reminders" : "Collection Mails", "Left out"]] as [string, string][]) : []),
    ...(supplier && p.qc_extra_checks_name
      ? ([["Extra Quality Checks", `${p.qc_extra_checks_name}${p.qc_extra_until ? ` until ${p.qc_extra_until.split("-").reverse().join("-")}` : ""}`]] as [string, string][])
      : []),
  ];
  return (
    <>
      <SidePanel title="GST And Credit">
        <SideRows rows={[...gstRows, ...creditRows]} />
      </SidePanel>
      {!supplier && p.gst_type === "overseas" && exportRows(p).length > 0 && (
        <SidePanel title="Export">
          <SideRows rows={exportRows(p, declarations, p.addresses.find((a) => a.is_notify))} />
        </SidePanel>
      )}
      {p.addresses.length > 0 && (
        <SidePanel title="Addresses">
          <ul className="address-list cards-2">
            {p.addresses.map((a) => (
              <li key={a.label} className="address-card">
                <div>
                  <strong>{a.label}</strong>
                </div>
                <div className="pre">{a.address}</div>
                <div className="small">
                  {[a.city, a.pincode, a.state_code ? stateName(a.state_code) : a.country, a.gstin && `GSTIN ${a.gstin}`]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
                {(a.is_billing || a.is_shipping || a.is_notify) && (
                  <div>
                    {a.is_billing && <span className="pill on">Billing</span>}
                    {a.is_shipping && <span className="pill on">Shipping</span>}
                    {a.is_notify && <span className="pill on">Notify</span>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </SidePanel>
      )}
      {supplier && (
        <SidePanel title="Bank Details">
          {(p.bank_accounts ?? []).length === 0 ? (
            <p className="small">
              <span className="pill warn">Missing</span> No bank account yet.
            </p>
          ) : (
            <ul className="address-list cards-2">
              {(p.bank_accounts ?? []).map((b) => (
                <li key={b.account_number} className="address-card">
                  <div>
                    <strong>{b.bank_name}</strong>
                    {b.is_main && <span className="pill on">Main</span>}
                    {b.verified_at && <span className="pill on">✓ Verified</span>}
                    {b.name_differs && <span className="pill warn">Name differs</span>}
                  </div>
                  <div>{b.account_number}</div>
                  <div className="small">{[b.holder_name, b.ifsc, b.branch].filter(Boolean).join(" · ")}</div>
                </li>
              ))}
            </ul>
          )}
        </SidePanel>
      )}
      {p.contacts.length > 0 && (
        <SidePanel title="Contacts">
          <ul className="address-list cards-2">
            {p.contacts.map((c, i) => (
              <li key={i} className="address-card">
                <div>
                  <strong>{c.name}</strong>
                  {c.designation && <span className="small"> · {c.designation}</span>}
                </div>
                <div>
                  {c.is_primary && <span className="pill on">Main</span>}
                  {c.kinds.map((k) => (
                    <span className="pill" key={k}>
                      {kindLabel(k)}
                    </span>
                  ))}
                </div>
                <div className="small">{[c.phone, c.email].filter(Boolean).join(" · ")}</div>
              </li>
            ))}
          </ul>
        </SidePanel>
      )}
    </>
  );
}

type GstinDetails = {
  status?: string;
  state_code: string;
  pan: string;
  legal_name: string;
  trade_name: string;
  gst_type: string;
  address: string;
  pincode: string;
  city: string;
  /** The additional places of business on the GST portal (Sandbox only). */
  places?: GstinPlace[];
};

type GstinPlace = { label: string; address: string; pincode: string; city: string };

/** A portal place as a party address (never a default one). */
function placeAddress(place: GstinPlace, stateCode: string): PartyAddress {
  return {
    label: place.label,
    address: place.address,
    pincode: place.pincode,
    city: place.city,
    state_code: stateCode,
    country: "India",
    gstin: "",
    is_billing: false,
    is_shipping: false,
  };
}

/** Whether the party already has this place: same PIN and the same start of address. */
function hasPlace(addresses: PartyAddress[], place: GstinPlace): boolean {
  const plain = (text: string) => text.toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 12);
  return addresses.some((a) => a.pincode.trim() === place.pincode && plain(a.address) === plain(place.address));
}

/** The GSTIN of one extra address, with "Fetch" to fill that address
 * (name, state, address, PIN). Everything stays editable afterwards. */
function AddressGstin(props: {
  value: string;
  onChange: (gstin: string) => void;
  onFound: (change: Partial<PartyAddress>) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const fetchDetails = async () => {
    setBusy(true);
    setNote("");
    try {
      const r = await api<GstinDetails>(`v1/gstin-lookup/?gstin=${props.value}`);
      props.onFound({
        label: r.trade_name || r.legal_name,
        address: r.address,
        pincode: r.pincode,
        city: r.city,
        state_code: r.state_code,
      });
      const found = r.legal_name ? `Found: ${r.legal_name}` : "Found.";
      setNote(r.status && r.status !== "Active" ? `${found} Warning: this GSTIN is ${r.status}.` : found);
    } catch (err) {
      setNote((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <span className="inline">
        <input value={props.value} maxLength={15} onChange={(e) => props.onChange(e.target.value.toUpperCase())} />
        <button type="button" className="secondary" disabled={props.value.length !== 15 || busy} onClick={fetchDetails}>
          Fetch
        </button>
      </span>
      {note && <span className="small">{note}</span>}
    </>
  );
}

/** The customer or vendor number, at the top of a party ledger form. */
export function PartyNumber(props: { party: Party; supplier: boolean }) {
  const { party: p, supplier } = props;
  const number = supplier ? p.vendor_number : p.customer_number;
  // Given by MyERP on Save and never changed after (Sidharth 2026-12-23).
  return (
    <Field name={supplier ? "Vendor Number" : "Customer Number"} short place="right">
      {number ? (
        <Locked on>
          <input value={number} readOnly />
        </Locked>
      ) : (
        <span className="small">Given on Save</span>
      )}
    </Field>
  );
}

/** The GSTIN, first among the party's details: it fills in the state and PAN
 * and can fetch the rest from the GST portal. */
export function GstinField(props: {
  party: Party;
  onChange: (p: Party) => void;
  /** The registered name found on the portal, to offer as the ledger's name. */
  onName: (name: string) => void;
}) {
  const { party: p } = props;
  const states = useStates();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  // Places on the portal that the party's addresses do not have yet.
  const [offer, setOffer] = useState<GstinPlace[]>([]);
  const registered = REGISTERED.includes(p.gst_type);
  const valid = p.gstin.length === 15;
  const set = (change: Partial<Party>) => props.onChange({ ...p, ...change });
  const onGstin = (raw: string) => {
    const v = raw.toUpperCase();
    const change: Partial<Party> = { gstin: v };
    // Typing a GSTIN makes the party a registered one, unless it already is.
    if (v && !REGISTERED.includes(p.gst_type)) change.gst_type = "regular";
    if (v.length >= 2 && states.some((s) => s.code === v.slice(0, 2))) change.state_code = v.slice(0, 2);
    if (v.length >= 12) change.pan = v.slice(2, 12);
    setNote("");
    setOffer([]);
    set(change);
  };
  const fetchDetails = async () => {
    setBusy(true);
    setNote("");
    setOffer([]);
    try {
      const r = await api<GstinDetails>(`v1/gstin-lookup/?gstin=${p.gstin}`);
      const change: Partial<Party> = { state_code: r.state_code, pan: r.pan, gst_type: r.gst_type || "regular" };
      const main: GstinPlace = { label: r.trade_name || r.legal_name, address: r.address, pincode: r.pincode, city: r.city };
      const places = [...(r.address ? [main] : []), ...(r.places ?? [])];
      if (r.address && p.addresses.length === 0)
        change.addresses = [
          {
            label: r.trade_name || r.legal_name,
            address: r.address,
            pincode: r.pincode,
            city: r.city,
            state_code: r.state_code,
            country: "India",
            gstin: "",
            is_billing: true,
            is_shipping: true,
          },
          ...(r.places ?? []).map((place) => placeAddress(place, r.state_code)),
        ];
      set(change);
      setOffer(p.addresses.length === 0 ? [] : places.filter((place) => !hasPlace(p.addresses, place)));
      props.onName(r.trade_name || r.legal_name);
      let found = r.legal_name ? `Found: ${r.legal_name}.` : "Found.";
      if (p.addresses.length === 0 && places.length > 1)
        found += ` The GST portal lists ${places.length} places of business; all are added under Addresses.`;
      setNote(r.status && r.status !== "Active" ? `${found} Warning: this GSTIN is ${r.status}.` : found);
    } catch (err) {
      setNote((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Field name="GSTIN" place="right" note={note && <span className="small">{note}</span>}>
        <span className="inline">
          <Locked on={isLocked(p.lock, "gstin")}>
            <input required={registered} value={p.gstin} maxLength={15} onChange={(e) => onGstin(e.target.value)} />
          </Locked>
          <button type="button" className="secondary" disabled={!valid || busy} onClick={fetchDetails}>
            Fetch
          </button>
        </span>
      </Field>
      {offer.length > 0 && (
        <div className="help-note lf-span3">
          <strong>
            {offer.length === 1
              ? "1 place of business on the GST portal is not in Addresses:"
              : `${offer.length} places of business on the GST portal are not in Addresses:`}
          </strong>
          <ul>
            {offer.map((place, i) => (
              <li key={i}>
                {place.label}: {[place.address, place.pincode].filter(Boolean).join(", ")}
              </li>
            ))}
          </ul>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              set({ addresses: [...p.addresses, ...offer.map((place) => placeAddress(place, p.gstin.slice(0, 2)))] });
              setOffer([]);
            }}
          >
            {offer.length === 1 ? "Add this address" : `Add these ${offer.length} addresses`}
          </button>
        </div>
      )}
    </>
  );
}

/** What "Fetch" or "Search LEI register" found in a free overseas register (core/foreign_lookup.py). */
export type ForeignDetails = {
  number: string;
  valid: boolean;
  legal_name: string;
  address: string;
  city: string;
  postcode: string;
  status: string;
  source: string;
};

const EU_COUNTRIES = [
  "Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Czechia", "Denmark", "Estonia",
  "Finland", "France", "Germany", "Greece", "Hungary", "Ireland", "Italy", "Latvia", "Lithuania", "Luxembourg",
  "Malta", "Netherlands", "Poland", "Portugal", "Romania", "Slovakia", "Slovenia", "Spain", "Sweden",
];

/** Under the Tax Number: which number to type for the country, and where it is checked. */
export function taxNumberHint(country: string): string {
  if (EU_COUNTRIES.includes(country)) return "VAT number (EU check: VIES)";
  const known: Record<string, string> = {
    "United Kingdom": "VAT number, GB + 9 digits (UK check: HMRC)",
    Norway: "Organisation number, 9 digits (Brønnøysund Register)",
    Australia: "ABN, 11 digits (ABN Lookup)",
    China: "Unified Social Credit Code, 18 characters (checked for typos)",
    "United States": "EIN, as the party gives it",
    "United Arab Emirates": "TRN, as the party gives it",
  };
  return known[country] ?? "As the party gives it; an LEI (20 characters) is checked in the LEI register";
}

/** The found address as the party's one billing and shipping address. */
function foreignAddress(r: ForeignDetails, label: string, country: string): PartyAddress {
  return {
    label,
    address: r.address,
    pincode: r.postcode,
    city: r.city,
    state_code: "",
    country,
    gstin: "",
    is_billing: true,
    is_shipping: true,
  };
}

/** Fill a party from what a register found: the address only when it has none yet. */
function fillFrom(p: Party, r: ForeignDetails, label: string): { change: Partial<Party>; added: boolean } {
  const added = !!r.address && p.addresses.length === 0;
  return {
    change: {
      tax_number: r.number || p.tax_number,
      ...(added ? { addresses: [foreignAddress(r, label, p.country)] } : {}),
    },
    added,
  };
}

const titleCase = (name: string) =>
  name === name.toUpperCase() ? name.toLowerCase().replace(/(^|[\s(.-])(\p{L})/gu, (m) => m.toUpperCase()) : name;

/** An overseas party's Tax Number, with "Fetch" from the free register of its country
 * (EU VIES, HMRC, Brønnøysund, ABN Lookup, or GLEIF for an LEI). Everything stays editable. */
export function ForeignTaxField(props: { party: Party; onChange: (p: Party) => void; onName?: (name: string) => void }) {
  const { party: p } = props;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const number = p.tax_number ?? "";
  const fetchDetails = async () => {
    setBusy(true);
    setNote(null);
    try {
      const r = await api<ForeignDetails>(
        `v1/foreign-lookup/?country=${encodeURIComponent(p.country)}&number=${encodeURIComponent(number)}`,
      );
      const name = titleCase(r.legal_name);
      const { change, added } = fillFrom(p, r, name || p.country);
      props.onChange({ ...p, ...change });
      if (name) props.onName?.(name);
      const when = new Date().toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" });
      let text = r.legal_name ? `${r.legal_name} (${r.source}, checked ${when}).` : `The number is valid (${r.source}, checked ${when}).`;
      if (!r.legal_name) text += " This register gives no name or address: enter them by hand.";
      else text += added ? " The name and the address are filled in; change anything before Save." : " The name is filled in.";
      if (r.status && r.status !== "Valid" && r.status !== "Active") text += ` Warning: ${r.status}.`;
      setNote({ ok: true, text });
    } catch (err) {
      setNote({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Field
      name="Tax Number"
      hint={taxNumberHint(p.country)}
      note={
        note && (
          <span className="small">
            {note.ok ? <strong className="found-ok">Found and valid: </strong> : null}
            {note.text}
          </span>
        )
      }
    >
        <span className="inline">
          {/* Not locked when in use: parties already in use get their tax number added later. */}
          <input
            value={number}
            maxLength={40}
            onChange={(e) => {
              setNote(null);
              props.onChange({ ...p, tax_number: e.target.value.toUpperCase() });
            }}
          />
          <button type="button" className="secondary" disabled={!number.trim() || !p.country || busy} onClick={fetchDetails}>
            Fetch
          </button>
        </span>
    </Field>
  );
}

/** "Search LEI register" beside an overseas party's name: firms of its country that hold an
 * LEI (GLEIF, free). Picking one fills the name, the LEI as Tax Number when it has none, and the address. */
export function LeiSearch(props: { name: string; party: Party; onChange: (p: Party) => void; onName: (name: string) => void }) {
  const { party: p } = props;
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<ForeignDetails[] | null>(null);
  const [note, setNote] = useState("");
  const search = async () => {
    setBusy(true);
    setNote("");
    try {
      const r = await api<{ results: ForeignDetails[] }>(
        `v1/lei-search/?country=${encodeURIComponent(p.country)}&name=${encodeURIComponent(props.name)}`,
      );
      setFound(r.results);
    } catch (err) {
      setFound(null);
      setNote((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const pick = (r: ForeignDetails) => {
    const name = titleCase(r.legal_name);
    const { change } = fillFrom(p, { ...r, number: p.tax_number ? p.tax_number : r.number }, name);
    props.onChange({ ...p, ...change });
    props.onName(name);
    setFound(null);
    setNote(`Filled from the LEI register: ${r.legal_name}, LEI ${r.number}.`);
  };
  return (
    <>
      <button type="button" className="secondary" disabled={props.name.trim().length < 3 || !p.country || busy} onClick={search}>
        Search LEI register
      </button>
      {found && (
        <div className="lei-pick">
          {found.map((r) => (
            <button type="button" key={r.number} className="lei-pick-row" onClick={() => pick(r)}>
              <strong>{r.legal_name}</strong>
              <span className="small">
                {" "}
                LEI {r.number} · {r.status}
              </span>
              <span className="lei-pick-address">{r.address}</span>
            </button>
          ))}
          <div className="lei-pick-row none">
            {found.length === 0 ? `No firm of ${p.country} with an LEI matches this name. ` : "Not in the list? "}
            Most smaller traders hold no LEI.{" "}
            <button type="button" className="link" onClick={() => setFound(null)}>
              Close this and enter the details by hand
            </button>
          </div>
        </div>
      )}
      {note && <span className="small">{note}</span>}
    </>
  );
}
