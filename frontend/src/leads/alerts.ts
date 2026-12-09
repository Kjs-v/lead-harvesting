import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Company } from "./types";

/** A lead worth a pop-up: a buyer asking to buy now, or a very good match. */
export const HOT_SCORE = 80;
export const isHot = (c: Company) => c.category === "active_demand" || c.score >= HOT_SCORE;

const KEY = "leads_alerts_on";
const CHECK_MS = 30_000;
const PAGE = 200;            // the most the server returns in one call
const MAX_PER_CHECK = 5_000; // safety stop
type State = "unsupported" | "blocked" | "off" | "on";

function initial(): State {
  if (typeof Notification === "undefined") return "unsupported";
  if (Notification.permission === "denied") return "blocked";
  let saved: string | null = null;
  try { saved = localStorage.getItem(KEY); } catch { /* storage blocked */ }
  return Notification.permission === "granted" && saved === "1" ? "on" : "off";
}

/**
 * Browser pop-ups for hot leads. Checks every 30 s, also while the tab is in the background,
 * and only for leads that arrived after the page was opened.
 */
export function useHotLeadAlerts(onOpen: (id: number) => void) {
  const [state, setState] = useState<State>(initial);
  const since = useRef<string | null>(null); // server time of the newest lead already seen
  const shown = useRef(new Set<number>());
  const openRef = useRef(onOpen);
  openRef.current = onOpen;

  const toggle = useCallback(async () => {
    if (state === "on") {
      setState("off");
      try { localStorage.setItem(KEY, "0"); } catch { /* ignore */ }
      return;
    }
    if (typeof Notification === "undefined") return;
    const p = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
    const next: State = p === "granted" ? "on" : p === "denied" ? "blocked" : "off";
    setState(next);
    try { localStorage.setItem(KEY, next === "on" ? "1" : "0"); } catch { /* ignore */ }
  }, [state]);

  useEffect(() => {
    if (state !== "on") return;
    let stopped = false;

    const check = async () => {
      try {
        if (since.current === null) {
          // Baseline: the newest lead now. Nothing older than this ever pops up.
          const r = await api.leads({ sort: "newest", limit: 1 });
          since.current = r.items[0]?.created_at ?? new Date().toISOString();
          r.items.forEach((c) => shown.current.add(c.id));
          return;
        }
        // Read every lead since the last check, page by page, so a big batch can't hide a hot lead.
        const items: Company[] = [];
        for (let offset = 0; offset < MAX_PER_CHECK; offset += PAGE) {
          const r = await api.leads({ sort: "newest", limit: PAGE, offset, found_from: since.current });
          items.push(...r.items);
          if (r.items.length < PAGE || items.length >= r.total) break;
        }
        if (stopped) return;
        const fresh = items.filter((c) => !shown.current.has(c.id));
        fresh.forEach((c) => shown.current.add(c.id));
        if (items[0]) since.current = items[0].created_at;
        const hot = fresh.filter(isHot);
        if (hot.length === 1) {
          const c = hot[0];
          const n = new Notification(c.category === "active_demand" ? "🔥 New buyer request" : `🎯 New lead, score ${c.score}`, {
            body: [c.name, c.country, c.products.slice(0, 3).join(", ")].filter(Boolean).join(" · "),
            tag: `lead-${c.id}`,
          });
          n.onclick = () => { window.focus(); openRef.current(c.id); n.close(); };
        } else if (hot.length > 1) {
          const demand = hot.filter((c) => c.category === "active_demand").length;
          const n = new Notification(`${hot.length} new hot leads`, {
            body: (demand ? `${demand} buyer request${demand > 1 ? "s" : ""}. ` : "") + hot.slice(0, 3).map((c) => c.name).join(", "),
            tag: "leads-batch",
          });
          n.onclick = () => { window.focus(); n.close(); };
        }
      } catch { /* offline or logged out: try again next time */ }
    };

    check();
    const t = setInterval(check, CHECK_MS);
    return () => { stopped = true; clearInterval(t); };
  }, [state]);

  return { state, toggle };
}
