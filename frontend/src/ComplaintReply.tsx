// The supplier's page for a complaint (Sidharth, 2026-12-06, preview
// mockups/supplier-complaints/2): opened from the private link in a complaint
// mail, without signing in. The supplier sees the complaint and replies "We
// accept, will act", "We disagree" or "Need more details", with a message and
// one file if they like. Served by buying/complaint_link.py.
import { useEffect, useState } from "react";
import { api, upload, API_ROOT } from "./api";
import { ErrorNote } from "./ErrorNote";

type Reply = { answer_label: string; who: string; at: string; text: string };
type Page = {
  state: "open" | "done" | "expired";
  company_name: string;
  number: string;
  supplier_name?: string;
  complaint_date?: string;
  complaint_type?: string;
  bill_no?: string;
  bill_date?: string;
  action_wanted?: string;
  reply_by?: string | null;
  description?: string;
  value_affected?: string;
  lines?: { item_name: string; batch: string; billed: string; affected: string; problem: string }[];
  answers?: [string, string][];
  replies?: Reply[];
};

const dmy = (iso?: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const when = (iso: string) => {
  const d = new Date(iso);
  return `${dmy(iso)} at ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true }).toLowerCase()}`;
};
const money = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 2 });

export function ComplaintReplyPage({ token }: { token: string }) {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<unknown>("");
  const [answer, setAnswer] = useState("");
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [sent, setSent] = useState<Reply | null>(null);
  const [busy, setBusy] = useState(false);
  const [fileKey, setFileKey] = useState(0);
  const path = `v1/public/complaint/${encodeURIComponent(token)}/`;

  useEffect(() => {
    api<Page>(path)
      .then((p) => {
        setPage(p);
        document.title = `Complaint ${p.number} · ${p.company_name}`;
      })
      .catch(setError);
  }, [path]);

  const send = async () => {
    setError("");
    setBusy(true);
    try {
      const form = new FormData();
      form.append("answer", answer);
      form.append("name", name);
      form.append("text", text);
      if (file) form.append("file", file);
      const p = await upload<Page>(path, form);
      setPage(p);
      setSent(p.replies?.[p.replies.length - 1] ?? null);
      setText("");
      setFile(null);
      setFileKey((k) => k + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  if (!page)
    return (
      <main className="reply-page">
        <div className="reply-card">{error ? <ErrorNote error={error} /> : <p>Loading…</p>}</div>
      </main>
    );

  const head = (
    <div className="reply-top">
      <div className="reply-logo">{page.company_name.slice(0, 1)}</div>
      <div>
        <b>{page.company_name}</b>
        <div className="small">{page.supplier_name ? `Complaint to ${page.supplier_name}` : "Complaint"}</div>
      </div>
    </div>
  );
  if (page.state === "expired")
    return (
      <main className="reply-page">
        <div className="reply-card">
          {head}
          <h1>{page.number}</h1>
          <p className="use-note">This link has expired. Please ask the buyer to send the complaint again.</p>
        </div>
      </main>
    );

  const lines = page.lines ?? [];
  return (
    <main className="reply-page">
      <div className="reply-card">
        {head}
        <div className="reply-order">
          <div>
            <h1>Complaint {page.number}</h1>
            <div className="small">
              Your invoice {page.bill_no} dt {dmy(page.bill_date)} · {lines.length} item{lines.length === 1 ? "" : "s"} · ₹{money(page.value_affected ?? "0")} affected
              {page.reply_by && ` · Reply wanted by ${dmy(page.reply_by)}`}
            </div>
          </div>
          <a className="button link" href={`${API_ROOT}/${path}pdf/`} target="_blank" rel="noreferrer">
            Download PDF
          </a>
        </div>
        <p>
          <b>Problem:</b> {page.complaint_type} · <b>Action Wanted:</b> {page.action_wanted}
        </p>
        {page.description && <p className="pre">{page.description}</p>}
        <div className="table-scroll">
          <table className="grid">
            <thead>
              <tr>
                <th>#</th>
                <th>Item</th>
                <th>Batch</th>
                <th className="num">Billed</th>
                <th className="num">Affected</th>
                <th>Problem Found</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>{l.item_name}</td>
                  <td>{l.batch}</td>
                  <td className="num nowrap">{l.billed}</td>
                  <td className="num nowrap">{l.affected}</td>
                  <td>{l.problem}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {!!page.replies?.length && (
          <div className="replies">
            {page.replies.map((r, i) => (
              <div key={i} className="reply comment">
                <b>{r.answer_label}</b> by {r.who} · {when(r.at)}
                {r.text && <div className="pre">"{r.text}"</div>}
              </div>
            ))}
          </div>
        )}

        {sent && (
          <div className="reply-done">
            <span className="pill on">Reply sent</span>
            <p>Thank you, {sent.who}. {page.company_name} has been told and will get back to you.</p>
            <p className="small">You can come back to this link to add to your reply.</p>
          </div>
        )}

        {page.state === "done" ? (
          <p className="use-note">This complaint has been settled. Thank you.</p>
        ) : (
          <div className="reply-form">
            <div className="field">
              <span className="fact-label">
                Your Reply<span className="req" />
              </span>
              <div className="radio-row">
                {(page.answers ?? []).map(([code, label]) => (
                  <label key={code}>
                    <input type="radio" name="answer" checked={answer === code} onChange={() => setAnswer(code)} /> {label}
                  </label>
                ))}
              </div>
            </div>
            <label className="field">
              <span className="fact-label">
                Your Name<span className="req" />
              </span>
              <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />
            </label>
            <label className="field">
              <span className="fact-label">
                Your Message<span className="req" />
              </span>
              <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
            </label>
            <label className="field">
              <span className="fact-label">Attach a File (optional: your credit note, lab report; PDF, image, Word or Excel up to 10 MB)</span>
              <input key={fileKey} type="file" accept=".pdf,.jpg,.jpeg,.png,.webp,.heic,.doc,.docx,.xls,.xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
            <ErrorNote error={error} />
            <div className="buttons">
              <button type="button" disabled={busy || !answer} onClick={send}>
                Send Reply
              </button>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
