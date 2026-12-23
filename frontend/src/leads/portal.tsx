// Send to portal: a lead becomes a buyer record in the KJS portal (kjs-global-site), where auto-assign gives it out.
import type { PortalState, PortalStatus } from "./types";

/** What each state means, in words (never colour alone). */
export const PORTAL_WORDS: Record<PortalStatus, string> = {
  waiting: "Waiting to go to the portal",
  sent: "Sent to portal",
  duplicate: "Already in the portal",
  refused: "Portal did not take it",
  failed: "Not sent (portal unreachable)",
  not_sent: "Can't be sent",
};

/** Sending again does nothing for these. */
export const PORTAL_DONE: PortalStatus[] = ["sent", "duplicate"];

export function PortalTag({ state }: { state: PortalState | null | undefined }) {
  if (!state) return null;
  const when = state.sent_at ? ` on ${new Date(state.sent_at).toLocaleDateString([], { day: "numeric", month: "short" })}` : "";
  const why = state.reason && !PORTAL_DONE.includes(state.status) ? `: ${state.reason}` : "";
  return (
    <span className={`ld-portal ld-portal-${state.status}`} title={`${PORTAL_WORDS[state.status]}${why}`}>
      {PORTAL_WORDS[state.status]}{state.status === "sent" ? when : ""}
    </span>
  );
}

/** One line for many results: "3 sent, 1 already in the portal, 1 can't be sent (no usable email or phone)". */
export function portalSummary(results: Record<string, PortalState>, on: boolean): string {
  const count: Partial<Record<PortalStatus, number>> = {};
  const why = new Set<string>();
  for (const r of Object.values(results)) {
    count[r.status] = (count[r.status] || 0) + 1;
    if (r.reason && (r.status === "not_sent" || r.status === "refused")) why.add(r.reason);
  }
  const parts = (Object.keys(count) as PortalStatus[]).map((s) => `${count[s]} ${PORTAL_WORDS[s].toLowerCase()}`);
  let text = parts.join(", ") + (why.size ? ` (${[...why].slice(0, 3).join("; ")})` : "");
  if (!on) text += ". The portal link is not set up yet: waiting leads go once it is.";
  return text;
}
