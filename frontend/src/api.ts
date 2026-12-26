// Small JSON client for the MyERP API. Sends the CSRF token Django sets in
// the "csrftoken" cookie (GET /api/auth/session/ makes sure it exists).

/** The record a duplicate clashed with (core/duplicates.py on the server). */
export type Existing = { kind: string; id: string; name: string; company?: string; new_tab?: boolean };

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly existing?: Existing,
    /** A draft the server kept although Submit was refused (core/attachments.py). */
    readonly keptDraft?: number,
    /** The whole answer, for refusals a screen shows in its own way (LedgerPosting.tsx). */
    readonly data?: unknown,
    /** The request's method: a refused change (POST, PATCH…) shows in the "Can't save yet" popup (ErrorNote.tsx). */
    readonly method?: string,
  ) {
    super(message);
  }
}

function existingOf(data: unknown): Existing | undefined {
  if (data && typeof data === "object" && "existing" in data) {
    const e = (data as { existing: unknown }).existing;
    if (e && typeof e === "object" && "kind" in e && "id" in e) return e as Existing;
  }
  return undefined;
}

function keptDraftOf(data: unknown): number | undefined {
  if (data && typeof data === "object" && ("attachments" in data || "missing_accounts" in data || "bill_check" in data) && "id" in data) {
    const id = (data as { id: unknown }).id;
    if (typeof id === "number") return id;
  }
  return undefined;
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

// DRF errors come as {"detail": "..."} or {"field": ["...", ...]}.
function errorMessage(data: unknown, status: number): string {
  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    if (typeof record.detail === "string") return record.detail;
    const text = flatten(Object.entries(record).filter(([k]) => k !== "existing" && k !== "missing_accounts" && k !== "expired_prices").map(([, v]) => v)).join(" ");
    if (text) return text;
  }
  return `Something went wrong (HTTP ${status}).`;
}

function flatten(values: unknown[]): string[] {
  return values.flatMap((v) =>
    typeof v === "string" ? [v] : Array.isArray(v) ? flatten(v) : v && typeof v === "object" ? flatten(Object.values(v)) : [],
  );
}

/** Where this tab's server lives: "/api", or "/g/<slug>/api" when the tab was
 * opened on another group of a shared address (tenancy GroupPathMiddleware), so
 * each tab keeps its own group. Every server address the screens build starts
 * with it, never with a bare "/api". */
export const API_ROOT = `${window.location.pathname.match(/^\/g\/[a-z0-9][a-z0-9-]*(?=\/)/)?.[0] ?? ""}/api`;

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export async function api<T>(path: string, body?: unknown, method?: Method): Promise<T> {
  const verb: Method = method ?? (body === undefined ? "GET" : "POST");
  const res = await fetch(`${API_ROOT}/${path}`, {
    method: verb,
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      ...(verb === "GET" ? {} : { "Content-Type": "application/json", "X-CSRFToken": csrfToken() }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data: unknown = res.status === 204 ? {} : await res.json().catch(() => ({}));
  if (verb !== "GET") tellWrite(res.ok, data);
  if (!res.ok) throw new ApiError(errorMessage(data, res.status), res.status, existingOf(data), keptDraftOf(data), data, verb);
  return data as T;
}

/** Every change sent to the server, accepted or refused, as a "myerp-write" event on the window:
 * the "Record Saved" pop-up (Saved.tsx) listens for it. */
function tellWrite(ok: boolean, data: unknown) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("myerp-write", { detail: { ok, data } }));
}

export type SignedIn = {
  signed_in: true;
  user: { email: string; name: string; is_owner: boolean };
  permissions: string[];
  /** Admin > Migration Tools is on for this customer (platform admins switch it off after cutover). */
  migration_tools?: boolean;
  /** The group of companies this screen works in (shown to owners in the top bar). */
  group?: { slug: string; name: string } | null;
};

export type Session = { signed_in: false; google_client_id: string } | SignedIn;

/** POST a form with a file (multipart); errors as for `api`. */
export async function upload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(`${API_ROOT}/${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { Accept: "application/json", "X-CSRFToken": csrfToken() },
    body: form,
  });
  const data: unknown = await res.json().catch(() => ({}));
  tellWrite(res.ok, data);
  if (!res.ok) throw new ApiError(errorMessage(data, res.status), res.status, existingOf(data), undefined, data, "POST");
  return data as T;
}

/** POST a form (with a file) and save the file the server sends back. */
export async function uploadForFile(path: string, form: FormData, filename: string): Promise<void> {
  const res = await fetch(`${API_ROOT}/${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfToken() },
    body: form,
  });
  if (!res.ok) {
    const data: unknown = await res.json().catch(() => ({}));
    throw new ApiError(errorMessage(data, res.status), res.status, existingOf(data), undefined, data, "POST");
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** POST JSON and save the file the server sends back (a PDF, say). */
export async function download(path: string, body: unknown, filename: string): Promise<void> {
  const res = await fetch(`${API_ROOT}/${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data: unknown = await res.json().catch(() => ({}));
    throw new ApiError(errorMessage(data, res.status), res.status, existingOf(data), undefined, data, "POST");
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
