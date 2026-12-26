import { useEffect, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";

/** Masters › Accounts › Party Verification › Check Reply (Sidharth, 2026-12-03, preview
 * mockups/party-verification/3): what a returned file asks to change, each with a check; tick the
 * changes to use and apply them, which marks the party verified. Served by core/party_replies.py. */

type Change = {
  key: string;
  area: string;
  action?: string;
  label: string;
  old: string;
  new: string;
  check: string;
  tone: "ok" | "warn" | "bad";
  blocked: boolean;
  use: boolean;
};
type Reply = {
  party: string;
  party_id: number;
  ledger: number | null;
  status_label: string;
  received_at: string;
  received_by: string;
  file_name: string;
  checked_by: string;
  confirmed: boolean;
  changes: Change[];
  can_edit: boolean;
};

const TONE: Record<string, string> = { ok: "small", warn: "warn", bad: "error" };
const when = (iso: string) => {
  const d = new Date(iso);
  return `${d.toLocaleDateString("en-GB").replace(/\//g, "-")} at ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true }).toLowerCase()}`;
};

export function PartyReplyPage({ companyId, partyId }: { companyId: number; partyId: number }) {
  const path = `v1/companies/${companyId}/party-verification/${partyId}/reply/`;
  const [r, setR] = useState<Reply | null>(null);
  const [use, setUse] = useState<Set<string>>(new Set());
  const [error, setError] = useState<unknown>("");
  const [done, setDone] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Reply>(path).then((got) => {
      setR(got);
      setUse(new Set(got.changes.filter((c) => c.use).map((c) => c.key)));
    }, setError);
  }, [path]);
  const back = () => closeThisTab(() => (window.location.hash = `#/companies/${companyId}/party-verification`));
  const apply = async () => {
    setBusy(true);
    setError("");
    try {
      const got = await api<{ applied: string[] }>(path, { use: [...use] });
      setDone(got.applied);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const toggle = (key: string, on: boolean) =>
    setUse((u) => {
      const next = new Set(u);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });
  const title = `Check Reply${r ? `: ${r.party}` : ""}`;
  return (
    <section className="page">
      <PageHeader
        title={title}
        crumbs={[{ label: "Party Verification", href: `#/companies/${companyId}/party-verification` }]}
        sub={r ? `Returned file "${r.file_name}", read on ${when(r.received_at)}${r.received_by ? ` (${r.received_by})` : ""}. Nothing changes until you apply.` : undefined}
        actions={
          <>
            {r?.can_edit && !done && (
              <button type="button" disabled={busy} onClick={apply}>
                {use.size ? "Apply Changes And Mark Verified" : "Mark Verified Without Changes"}
              </button>
            )}
            <button type="button" className="link" onClick={() => openTab(`${API_ROOT}/${path}file/?download=1`)}>
              Download Returned File
            </button>
            <button type="button" className="link" onClick={back}>
              Close
            </button>
          </>
        }
      />
      <ErrorNote error={error} />
      {done && (
        <p className="ok-note" role="status">
          {r?.party} is verified{done.length ? `. Changed: ${done.join("; ")}.` : ", with no changes."}{" "}
          {r?.ledger && <a href={`#/companies/${companyId}/ledgers?open=${r.ledger}`}>Open the party's ledger</a>}
        </p>
      )}
      {r && (
        <Section title="What Changes">
          <p className="small">
            {r.checked_by ? `Checked by ${r.checked_by}. ` : ""}
            {r.confirmed ? '"Yes, checked" picked.' : 'The party did not pick "Yes, checked".'}
          </p>
          {r.changes.length === 0 ? (
            <p>The file changes nothing.</p>
          ) : (
            <table className="report">
              <thead>
                <tr>
                  <th>Use</th>
                  <th>Detail</th>
                  <th>Now</th>
                  <th>Party Says</th>
                  <th>Check</th>
                </tr>
              </thead>
              <tbody>
                {r.changes.map((c) => (
                  <tr key={c.key}>
                    <td>
                      {c.blocked ? (
                        <span className="error" title="Cannot be used">
                          ✕
                        </span>
                      ) : (
                        <input type="checkbox" aria-label={`Use ${c.label}`} disabled={!!done || !r.can_edit} checked={use.has(c.key)} onChange={(e) => toggle(c.key, e.target.checked)} />
                      )}
                    </td>
                    <td>{c.label}</td>
                    <td className="small">{c.action === "remove" ? c.old : c.old ? <s>{c.old}</s> : "—"}</td>
                    <td>
                      <b>{c.new}</b>
                    </td>
                    <td className={TONE[c.tone] ?? "small"}>{c.check}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="small">
            Changes go through the party's own checks, as on its ledger screen: a GSTIN, PAN or GST type cannot change once the party is in use, and a PIN code must be in the PIN code list. Bank
            details are not ticked to start with: confirm them by phone first. Untick anything you do not want; it is left as it is.
          </p>
        </Section>
      )}
    </section>
  );
}
