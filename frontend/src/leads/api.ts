import type { BlockEntry, Company, CompanyDetail, Run, Task, PortalState } from "./types";

/**
 * When merged into the main site, call `configureLeadsApi` once with the site's API base URL and
 * a function that returns the logged-in user's auth headers (or rely on cookies with credentials).
 */
let base = "";
let authHeaders = (): Record<string, string> => {
  let t: string | null = null;
  try { t = sessionStorage.getItem("leads_token"); } catch { /* storage blocked */ }
  return t ? { Authorization: `Bearer ${t}` } : {};
};

/** Receives the auth headers the rejected request was sent with, so an old request can't sign out a new login. */
let onUnauthorized: ((sent: Record<string, string>) => void) | null = null;

export function configureLeadsApi(opts: {
  baseUrl?: string;
  headers?: () => Record<string, string>;
  /** Called when the server says "not signed in" (401), e.g. to show the login screen again. */
  onUnauthorized?: (sent: Record<string, string>) => void;
}) {
  if (opts.baseUrl !== undefined) base = opts.baseUrl;
  if (opts.headers) authHeaders = opts.headers;
  if (opts.onUnauthorized) onUnauthorized = opts.onUnauthorized;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const auth = authHeaders();
  const r = await fetch(base + path, {
    method,
    credentials: "same-origin",
    headers: { ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...auth },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) onUnauthorized?.(auth);
  if (r.status === 204) return undefined as T;
  const data = (await r.json().catch(() => null)) ?? {};
  if (!r.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d: { msg: string }) => d.msg).join("; ") : data.detail;
    throw new ApiError(r.status, detail || `Request failed (${r.status})`);
  }
  return data as T;
}

export type LeadFilters = Partial<{
  category: string; status: string; country: string; unit: string; product: string; buyer_type: string;
  min_score: number; verified_only: boolean; in_review: boolean; q: string; task_id: number; follow_up_due: boolean;
  found_from: string; found_to: string; has_purchasing: boolean; has_management: boolean;
  sort: string; offset: number; limit: number;
}>;

export function query(f: LeadFilters): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== "" && v !== false) p.set(k, String(v));
  return p.toString();
}

export const api = {
  leads: (f: LeadFilters) => call<{ total: number; items: Company[] }>("GET", `/api/leads?${query(f)}`),
  alerts: (since?: string) =>
    call<{ now: string; items: Company[]; more: boolean }>("GET", `/api/leads/alerts${since ? `?since=${encodeURIComponent(since)}` : ""}`),
  lead: (id: number) => call<CompanyDetail>("GET", `/api/leads/${id}`),
  updateLead: (id: number, patch: Partial<Pick<Company, "status" | "assigned_to" | "follow_up_at" | "nurture_until" | "in_review">>) =>
    call<CompanyDetail>("PATCH", `/api/leads/${id}`, patch),
  addActivity: (id: number, a: { type: string; body?: string; contact_id?: number; feedback?: "good" | "bad" }) =>
    call<CompanyDetail>("POST", `/api/leads/${id}/activities`, a),
  review: (id: number, approve: boolean) => call<{ approved: boolean }>("POST", `/api/leads/${id}/review?approve=${approve}`),
  merge: (id: number, into: number) => call<CompanyDetail>("POST", `/api/leads/${id}/merge-into/${into}`),
  deleteLead: (id: number, optOut: boolean) => call<void>("DELETE", `/api/leads/${id}?opt_out=${optOut}`),
  exportUrl: (f: LeadFilters) => `${base}/api/leads/export.csv?${query(f)}`,
  tasks: () => call<Task[]>("GET", "/api/leads/tasks"),
  createTask: (t: Task) => call<Task>("POST", "/api/leads/tasks", t),
  updateTask: (id: number, t: Task) => call<Task>("PUT", `/api/leads/tasks/${id}`, t),
  deleteTask: (id: number) => call<void>("DELETE", `/api/leads/tasks/${id}`),
  runTask: (id: number) => call<Task>("POST", `/api/leads/tasks/${id}/run`),
  runs: (id: number) => call<Run[]>("GET", `/api/leads/tasks/${id}/runs`),
  blocklist: () => call<BlockEntry[]>("GET", "/api/leads/blocklist"),
  addBlock: (b: Omit<BlockEntry, "id">) => call<BlockEntry>("POST", "/api/leads/blocklist", b),
  deleteBlock: (id: number) => call<void>("DELETE", `/api/leads/blocklist/${id}`),
  reports: (days: number) => call<Record<string, unknown>>("GET", `/api/leads/reports?days=${days}`),
  sendToPortal: (ids: number[]) =>
    call<{ on: boolean; results: Record<string, PortalState> }>("POST", "/api/leads/portal/send", { company_ids: ids }),
  portalState: (ids: number[]) =>
    call<{ on: boolean; items: Record<string, PortalState> }>("GET", `/api/leads/portal/state?ids=${ids.join(",")}`),
  fairContacts: (body: { fair: string; method: string; csv: string }) =>
    call<{ added: number; merged: number; skipped: { row: number; reason: string }[]; skipped_count: number }>(
      "POST", "/api/leads/fair-contacts", body),
  agentStatus: () => call<{ online: boolean; last_heartbeat: string | null; version: string | null; recent_errors: Run[] }>("GET", "/api/leads/agent-status"),
};

/** Only allow http(s) links in the UI (data comes from the open web). */
export function safeHref(url: string | null | undefined): string | undefined {
  return url && /^https?:\/\//i.test(url) ? url : undefined;
}

export async function downloadCsv(f: LeadFilters) {
  const auth = authHeaders();
  const r = await fetch(api.exportUrl(f), { headers: auth, credentials: "same-origin" });
  if (r.status === 401) onUnauthorized?.(auth);
  if (!r.ok) throw new ApiError(r.status, "Export failed");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = `kjs-leads-${new Date().toISOString().slice(0, 10)}.csv`;
  a.style.display = "none";
  document.body.appendChild(a); // some browsers only download from a link that is on the page
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
