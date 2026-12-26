import { useCallback, useEffect, useState } from "react";
import { api, type SignedIn, API_ROOT } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { Fold, hashParam, openTab } from "./Master";

/** Reports › Purchase › Form 131 Certificates (Sidharth, 2026-12-12, preview mockups/tds-payments/1 part C):
 * each quarter's TDS certificates (Form 131, earlier Form 16A) from TRACES through Sandbox, saved per
 * supplier by PAN, TDS in the books beside the certificate's, and "Email Ticked Suppliers". The Owner saves
 * the TRACES login once; Sandbox keeps the password. Served by buying/form131.py. */

type Row = {
  pan: string;
  supplier_id: number | null;
  supplier: string;
  books: string;
  certificate: number | null;
  on_certificate: string;
  difference: string;
  emails: string[];
  mailed_at: string | null;
  mailed_to: string;
};
type Page = {
  quarter: string;
  quarter_label: string;
  quarters: { value: string; label: string }[];
  tan: string;
  login: { saved_at: string; saved_by: string } | null;
  job: { status: string; message: string; made_at: string; checked_at: string | null; taken_in: boolean } | null;
  may_mail: boolean;
  rows: Row[];
};

const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const JOB_TEXT: Record<string, string> = {
  created: "Asked TRACES; waiting",
  queued: "Waiting for TRACES",
  in_progress: "TRACES is making them",
  succeeded: "In",
  failed: "TRACES could not make them",
};

export function Form131Page({ companyId, session }: { companyId: number; session: SignedIn }) {
  const [quarter, setQuarter] = useState(hashParam("quarter") || "");
  const [data, setData] = useState<Page | null>(null);
  const [error, setError] = useState<unknown>("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");
  const [loginOpen, setLoginOpen] = useState(false);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [differs, setDiffers] = useState(false);
  const owner = session.user.is_owner;
  const load = useCallback(() => {
    api<Page>(`v1/companies/${companyId}/form-131/${quarter ? `?quarter=${quarter}` : ""}`).then((p) => {
      setData(p);
      if (!quarter) setQuarter(p.quarter.slice(0, 10));
    }, setError);
  }, [companyId, quarter]);
  useEffect(load, [load]);
  const printing = usePrintMenu({ title: `Form 131 certificates: ${data?.quarter_label ?? ""}`, scope: "" });
  const run = async (work: () => Promise<void>) => {
    setError("");
    setNote("");
    setBusy(true);
    try {
      await work();
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const saveLogin = () =>
    run(async () => {
      await api(`v1/companies/${companyId}/form-131/login/`, { password });
      setPassword("");
      setLoginOpen(false);
      setNote("The TRACES login is saved.");
      load();
    });
  const ask = () =>
    run(async () => {
      await api(`v1/companies/${companyId}/form-131/ask/`, { quarter });
      setNote("TRACES has been asked. It can take from a few minutes to some hours; this page is checked every hour and a bell tells you when they are in.");
      load();
    });
  const check = () =>
    run(async () => {
      await api(`v1/companies/${companyId}/form-131/check/`, { quarter });
      load();
    });
  const mail = (anyway: boolean) =>
    run(async () => {
      const got = await api<{ sent: string[] }>(`v1/companies/${companyId}/form-131/mail/`, { quarter, pans: [...ticked], anyway });
      setNote(`Mailed to ${got.sent.join(", ")}.`);
      setTicked(new Set());
      setDiffers(false);
      load();
    });
  const rows = data?.rows ?? [];
  const mailable = rows.filter((r) => r.certificate && r.emails.length);
  const tick = (pan: string) =>
    setTicked((t) => {
      const next = new Set(t);
      if (next.has(pan)) next.delete(pan);
      else next.add(pan);
      return next;
    });
  const tickedDiffer = rows.some((r) => ticked.has(r.pan) && r.difference);
  const job = data?.job;
  return (
    <section className="page">
      <PageHeader
        title="Form 131 Certificates"
        crumbs={[{ label: "Reports › Purchase", href: `#/companies/${companyId}/form-131` }]}
        sub="Each supplier's TDS certificate for a quarter (Form 131, earlier Form 16A), from TRACES, beside the TDS in the books."
        actions={printing.menu(printing.items)}
      />
      <ErrorNote error={error} />
      {note && <p className="use-note">{note}</p>}
      {printing.panel}
      {data && (
        <Fold title="Quarter" open>
          <div className="item-fields">
            <label>
              Quarter
              <Combobox
                value={quarter}
                onChange={(v) => {
                  setQuarter(v);
                  setTicked(new Set());
                }}
                options={data.quarters}
              />
            </label>
            <label>
              TAN
              <input readOnly value={data.tan || "Not set on the company"} />
            </label>
            <label>
              TRACES Login
              <input readOnly value={data.login ? `Saved ${showDate(data.login.saved_at)}${data.login.saved_by ? ` by ${data.login.saved_by}` : ""}` : "Not saved yet"} />
            </label>
            <label>
              From TRACES
              <input readOnly value={job ? `${JOB_TEXT[job.status] ?? job.status}${job.message ? `: ${job.message}` : ""} (asked ${showDate(job.made_at)})` : "Not asked yet"} />
            </label>
          </div>
          <div className="buttons no-print">
            {owner && !loginOpen && (
              <button type="button" className="secondary" onClick={() => setLoginOpen(true)}>
                {data.login ? "Change TRACES Login" : "Save TRACES Login"}
              </button>
            )}
            {job && !job.taken_in && job.status !== "failed" && (
              <button type="button" className="secondary" disabled={busy} onClick={check}>
                Check Now
              </button>
            )}
            {data.may_mail && (
              <button type="button" disabled={busy || !data.login} onClick={ask}>
                {job?.taken_in ? "Get Again From TRACES" : "Get From TRACES"}
              </button>
            )}
          </div>
          {loginOpen && (
            <div className="use-note no-print">
              <label>
                <b>TRACES password for TAN {data.tan}</b>
                <input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} />
              </label>
              <p className="small">It goes to Sandbox, which keeps it and signs in to TRACES to get the certificates. MyERP does not keep the password.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setLoginOpen(false)}>
                  Cancel
                </button>
                <button type="button" disabled={busy || !password} onClick={saveLogin}>
                  Save
                </button>
              </div>
            </div>
          )}
          <p className="small no-print">TRACES has the certificates only after the quarter's TDS return is processed, about two weeks after filing.</p>
        </Fold>
      )}
      {data && (
        <Fold title="Suppliers" open summary={`${rows.filter((r) => r.certificate).length} of ${rows.length} with a certificate`}>
          <div className="table-scroll">
            <table className="grid po-lines">
              <thead>
                <tr>
                  {data.may_mail && <th className="no-print">Mail</th>}
                  <th>Supplier</th>
                  <th>PAN</th>
                  <th className="num">TDS In Our Books ₹</th>
                  <th className="num">TDS On Certificate ₹</th>
                  <th>Certificate</th>
                  <th>Emailed</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={7} className="small">
                      No TDS in the books and no certificates for {data.quarter_label}.
                    </td>
                  </tr>
                )}
                {rows.map((r) => (
                  <tr key={r.pan || r.supplier}>
                    {data.may_mail && (
                      <td className="no-print">
                        <input
                          type="checkbox"
                          aria-label={`Mail ${r.supplier}`}
                          disabled={!r.certificate || !r.emails.length}
                          title={!r.certificate ? "No certificate yet" : !r.emails.length ? "No email on the supplier" : undefined}
                          checked={ticked.has(r.pan)}
                          onChange={() => tick(r.pan)}
                        />
                      </td>
                    )}
                    <td>{r.supplier}</td>
                    <td>{r.pan || <span className="small">No PAN</span>}</td>
                    <td className="num">{money(r.books)}</td>
                    <td className="num">
                      {r.certificate ? (r.on_certificate ? money(r.on_certificate) : <span className="small">See PDF</span>) : "—"}
                      {r.difference && <div className="small rate-short">₹{money(r.difference)} {Number(r.difference) < 0 ? "short" : "more"}</div>}
                    </td>
                    <td>
                      {r.certificate ? (
                        <button type="button" className="link" onClick={() => openTab(`${API_ROOT}/v1/form-131/${r.certificate}/pdf/`)}>
                          Form 131 PDF
                        </button>
                      ) : (
                        <span className="small">{job?.taken_in ? "Not on TRACES" : "Not in yet"}</span>
                      )}
                    </td>
                    <td>{r.mailed_at ? `${showDate(r.mailed_at)} to ${r.mailed_to}` : r.certificate && !r.emails.length ? <span className="small">No email on the supplier</span> : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.may_mail && mailable.length > 0 && (
            <div className="buttons no-print">
              <button type="button" className="link" onClick={() => setTicked(new Set(mailable.filter((r) => !r.mailed_at).map((r) => r.pan)))}>
                Tick Not Yet Emailed
              </button>
              {differs && tickedDiffer ? (
                <button type="button" className="link danger" disabled={busy} onClick={() => mail(true)}>
                  Email Anyway
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy || ticked.size === 0}
                  onClick={() => {
                    if (tickedDiffer) setDiffers(true);
                    else mail(false);
                  }}
                >
                  Email Ticked Suppliers
                </button>
              )}
            </div>
          )}
          {differs && tickedDiffer && (
            <p className="use-note no-print">
              Some ticked certificates differ from the books (usually a challan not matched or a return still to be corrected). Untick them, or click "Email Anyway".
            </p>
          )}
          <p className="small">
            "TDS In Our Books" is the quarter's TDS as the TDS Register has it, by PAN. "TDS On Certificate" is read from the PDF where it shows the summary table as text; otherwise "See PDF". Each
            supplier gets one mail from the company's mail account to its first email (accounts contacts first), a copy to you, with its certificate attached.
          </p>
        </Fold>
      )}
    </section>
  );
}
