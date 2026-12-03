import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Attachments } from "./Attachments";
import { Section } from "./Brand";
import { Combobox } from "./Combobox";
import { money, type Company } from "./Companies";
import { ErrorNote } from "./ErrorNote";
import { TdsSectionPicker } from "./Tds";

/** A supplier's lower or nil TDS certificates (section 197, now 395; Sidharth, 2026-12-02,
 * previews mockups/lower-tds/1): one line each, with how much of its limit is used. Only an
 * Owner adds or changes them; each is saved at once with "Done", apart from the ledger's Save. */

export type TdsCertificate = {
  id: number;
  company: number;
  company_name: string;
  number: string;
  section: string;
  section_shown: string;
  normal_rate: string;
  rate: string;
  valid_from: string;
  valid_to: string;
  limit: string;
  notes: string;
  used: string;
  left: string;
  bills: number;
  in_use: boolean;
  status: string;
};

type Draft = { id: number | null; company: string; number: string; section: string; rate: string; valid_from: string; valid_to: string; limit: string; notes: string };

const dmy = (iso: string) => iso.split("-").reverse().join("-");

const blank = (companyId: number): Draft => ({
  id: null,
  company: String(companyId),
  number: "",
  section: "",
  rate: "",
  valid_from: "",
  valid_to: "",
  limit: "",
  notes: "",
});

function fromRow(c: TdsCertificate): Draft {
  return {
    id: c.id,
    company: String(c.company),
    number: c.number,
    section: c.section,
    rate: c.rate,
    valid_from: c.valid_from,
    valid_to: c.valid_to,
    limit: c.limit,
    notes: c.notes,
  };
}

export function TdsCertificates(props: { partyId?: number; companyId: number; pan?: string }) {
  const { partyId, companyId } = props;
  const [rows, setRows] = useState<TdsCertificate[]>([]);
  const [canEdit, setCanEdit] = useState(false);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!partyId) return;
    api<{ rows: TdsCertificate[]; can_edit: boolean }>(`v1/parties/${partyId}/tds-certificates/`).then((r) => {
      setRows(r.rows);
      setCanEdit(r.can_edit);
    }, setError);
  }, [partyId]);
  useEffect(load, [load]);
  useEffect(() => {
    if (canEdit) api<Company[]>("v1/companies/").then(setCompanies, () => undefined);
  }, [canEdit]);

  if (!partyId) {
    return (
      <Section title="Lower TDS Certificates">
        <p className="small">Save the supplier first, then add its lower or nil TDS certificates here.</p>
      </Section>
    );
  }

  const set = (patch: Partial<Draft>) => setDraft((d) => (d ? { ...d, ...patch } : d));
  const editing = draft ? rows.find((r) => r.id === draft.id) : undefined;
  const locked = !!editing?.in_use;

  const save = async () => {
    if (!draft) return;
    setError("");
    setBusy(true);
    const body = { ...draft, company: Number(draft.company) };
    try {
      if (draft.id) await api(`v1/tds-certificates/${draft.id}/`, body, "PUT");
      else await api(`v1/parties/${partyId}/tds-certificates/`, body, "POST");
      setDraft(null);
      load();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!draft?.id) return;
    setError("");
    try {
      await api(`v1/tds-certificates/${draft.id}/`, undefined, "DELETE");
      setDraft(null);
      load();
    } catch (err) {
      setError(err);
    }
  };

  const form = draft && (
    <div className="address-card">
      <div className="row">
        <label>
          <span className="req">Company</span>
          {locked ? (
            <input value={editing?.company_name ?? ""} disabled />
          ) : (
            <Combobox
              value={draft.company}
              options={companies.map((c) => ({ value: String(c.id), label: c.name }))}
              onChange={(v) => set({ company: v })}
              ariaLabel="Company"
            />
          )}
          <span className="small">The certificate names one deductor (its TAN).</span>
        </label>
        <label>
          <span className="req">Certificate No.</span>
          <input value={draft.number} disabled={locked} onChange={(e) => set({ number: e.target.value.toUpperCase() })} />
          <span className="small">As on the certificate from TRACES.</span>
        </label>
        <label>
          <span className="req">Section</span>
          {locked ? <input value={editing?.section_shown ?? draft.section} disabled /> : <TdsSectionPicker value={draft.section} onChange={(section) => set({ section })} empty="Pick a section" />}
        </label>
        <label>
          <span className="req">Rate %</span>
          <input inputMode="decimal" value={draft.rate} disabled={locked} onChange={(e) => set({ rate: e.target.value })} />
          <span className="small">0 for a nil certificate.</span>
        </label>
      </div>
      <div className="row">
        <label>
          <span className="req">Valid From</span>
          <input type="date" value={draft.valid_from} disabled={locked} onChange={(e) => set({ valid_from: e.target.value })} />
        </label>
        <label>
          <span className="req">Valid To</span>
          <input type="date" value={draft.valid_to} min={draft.valid_from || undefined} disabled={locked} onChange={(e) => set({ valid_to: e.target.value })} />
          <span className="small">Within one financial year.</span>
        </label>
        <label>
          <span className="req">Amount Limit</span>
          <input inputMode="decimal" value={draft.limit} disabled={locked} onChange={(e) => set({ limit: e.target.value })} />
          <span className="small">Bills (before GST) the lower rate covers.</span>
        </label>
        <label>
          Notes
          <input value={draft.notes} onChange={(e) => set({ notes: e.target.value })} />
        </label>
      </div>
      {locked && <p className="small">A bill has used this certificate, so only its notes can change. Add a revised certificate as a new line.</p>}
      {draft.id ? <Attachments type="tds_certificate" id={draft.id} /> : <p className="small">Attach the certificate's PDF after "Done".</p>}
      <ErrorNote error={error} />
      <div className="row" style={{ gap: "8px" }}>
        <button type="button" onClick={save} disabled={busy}>
          Done
        </button>
        <button type="button" className="link" onClick={() => (setDraft(null), setError(""))}>
          Cancel
        </button>
        {draft.id && !locked && (
          <button type="button" className="link danger" onClick={remove}>
            Remove
          </button>
        )}
      </div>
    </div>
  );

  return (
    <Section title="Lower TDS Certificates">
      <p className="small">
        A lower or nil TDS certificate the supplier got for one of your companies. Bills in its dates and section take
        its rate until its limit is used, then the normal rate. It covers every supplier with the same PAN
        {props.pan ? ` (${props.pan})` : ""}.
      </p>
      {rows.length === 0 && !draft && <p className="small">No certificates.</p>}
      {rows.length > 0 && (
        <table className="row-list">
          <thead>
            <tr>
              <th>Company</th>
              <th>Certificate No.</th>
              <th>Section</th>
              <th className="num">Rate</th>
              <th>Valid</th>
              <th className="num">Limit</th>
              <th className="num">Used</th>
              <th className="num">Left</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((c) =>
              draft?.id === c.id ? (
                <tr key={c.id}>
                  <td colSpan={10} className="row-open">
                    {form}
                  </td>
                </tr>
              ) : (
                <tr key={c.id}>
                  <td>{c.company_name}</td>
                  <td>
                    <b>{c.number}</b>
                    {c.notes && <div className="small">{c.notes}</div>}
                  </td>
                  <td>{c.section_shown}</td>
                  <td className="num">
                    {c.rate}%{c.normal_rate && <div className="small">{Number(c.rate) ? `normal ${c.normal_rate}%` : "nil"}</div>}
                  </td>
                  <td>
                    {dmy(c.valid_from)} to {dmy(c.valid_to)}
                  </td>
                  <td className="num">{money(c.limit)}</td>
                  <td className="num">
                    {money(c.used)}
                    {c.bills > 0 && <div className="small">on {c.bills} bill{c.bills === 1 ? "" : "s"}</div>}
                  </td>
                  <td className="num">{money(c.left)}</td>
                  <td>
                    {c.status === "Valid" ? <span className="tag">Valid</span> : <span className="small">{c.status}</span>}
                  </td>
                  <td className="row-edit">
                    {canEdit && !draft && (
                      <button type="button" className="link" onClick={() => setDraft(fromRow(c))}>
                        Edit
                      </button>
                    )}
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      )}
      {draft && draft.id === null && form}
      {!draft && <ErrorNote error={error} />}
      {canEdit && !draft && (
        <button type="button" className="link" onClick={() => setDraft(blank(companyId))}>
          + Add Certificate
        </button>
      )}
    </Section>
  );
}
