import type { ReactNode } from "react";
import type { Badge, Contact, Department } from "./types";

const BADGE_TEXT: Record<Badge, string> = {
  verified: "Verified", likely: "Likely", unconfirmed: "Unconfirmed", guessed: "Guessed", dead: "Dead",
};

export function BadgePill({ badge }: { badge: Badge | null }) {
  if (!badge) return null;
  return <span className={`ld-badge ld-badge-${badge}`}>{BADGE_TEXT[badge]}</span>;
}

export const DEPARTMENT_LABEL: Record<Department, string> = {
  purchasing: "Purchasing", management: "Management", sales: "Sales", general: "General",
};
const DEPARTMENT_RANK: Record<Department, number> = { purchasing: 0, management: 1, sales: 2, general: 3 };

export function DepartmentTag({ department }: { department: Department | null }) {
  if (!department) return null;
  return <span className={`ld-dept ld-dept-${department}`}>{DEPARTMENT_LABEL[department]}</span>;
}

/** Most useful contact first: purchasing, management, sales, general; named people first within each.
 * A guessed email (info@ + the website's domain, never seen anywhere) always comes last. */
export function bestFirst(contacts: Contact[]): Contact[] {
  const rank = (c: Contact) =>
    (c.email && c.email_badge === "guessed" ? 100 : 0) + (c.department ? DEPARTMENT_RANK[c.department] : 4) * 2 + (c.name ? 0 : 1);
  return [...contacts].sort((a, b) => rank(a) - rank(b) || a.id - b.id);
}

export const CATEGORY_LABEL: Record<string, string> = {
  active_demand: "🔥 Active demand", prospect: "🎯 Prospect", needs_contact: "📭 Needs contact",
};

export function ScoreChip({ score }: { score: number }) {
  const tone = score >= 70 ? "high" : score >= 40 ? "mid" : "low";
  return <span className={`ld-score ld-score-${tone}`} title={`Score ${score} of 100`}>{score}</span>;
}

/** Plain words for each sales status (the stored value stays the same). */
export const STATUS_LABEL: Record<string, string> = {
  new: "New", contacted: "Contacted", sample: "Sample sent", negotiation: "Talking price",
  won: "Won – customer", lost: "Lost", opted_out: "Asked not to be contacted",
};

/** Where a lead is in the sales pipeline, as a coloured pill. */
export function StatusPill({ status }: { status: string }) {
  return <span className={`ld-status ld-status-${status}`}>{STATUS_LABEL[status] ?? status}</span>;
}

/** One score reason ("+10 buyer type: importer", "-30 marked bad by sales", "review: ...") as a tinted chip. */
export function ReasonChip({ reason }: { reason: string }) {
  const tone = reason.startsWith("-") ? "bad" : reason.startsWith("review") ? "warn" : "good";
  return <li className={`ld-reason ld-reason-${tone}`}>{reason}</li>;
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="ld-error" role="alert">{error}</div> : null;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="ld-empty">{children}</div>;
}

/** Server times are UTC. Strings without a zone (from SQLite) must not be read as local time. */
export function parseServerDate(s: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) || !s.includes("T") ? s : s + "Z");
}

/** Day only, in the user's own calendar ("17/12/2026"). */
export function fmtDay(s: string | null | undefined) {
  return s ? parseServerDate(s).toLocaleDateString() : "—";
}

/** Hours and minutes only ("3:50 pm"). */
export function fmtTime(s: string | null | undefined) {
  return s ? parseServerDate(s).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
}

/** "2027-03-01" -> "Mar 2027" */
export function fmtMonth(isoDate: string) {
  const [y, m] = isoDate.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString([], { month: "short", year: "numeric" });
}

export function fmtDate(s: string | null | undefined) {
  return s ? parseServerDate(s).toLocaleString() : "—";
}

/** UTC server time -> value for <input type="datetime-local"> in the user's own time zone. */
export function toLocalInput(s: string | null | undefined): string {
  if (!s) return "";
  const d = parseServerDate(s);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function errMsg(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}

/** Comma-separated text <-> list helpers for simple form inputs. */
export const toList = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);
export const fromList = (l: string[]) => l.join(", ");
