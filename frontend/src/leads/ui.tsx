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

/** Most useful contact first: purchasing, management, sales, general; named people first within each. */
export function bestFirst(contacts: Contact[]): Contact[] {
  const rank = (c: Contact) => (c.department ? DEPARTMENT_RANK[c.department] : 4) * 2 + (c.name ? 0 : 1);
  return [...contacts].sort((a, b) => rank(a) - rank(b) || a.id - b.id);
}

export const CATEGORY_LABEL: Record<string, string> = {
  active_demand: "🔥 Active demand", prospect: "🎯 Prospect", needs_contact: "📭 Needs contact",
};

export function ScoreChip({ score }: { score: number }) {
  const tone = score >= 70 ? "high" : score >= 40 ? "mid" : "low";
  return <span className={`ld-score ld-score-${tone}`}>{score}</span>;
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
