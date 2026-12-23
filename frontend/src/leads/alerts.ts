import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Company } from "./types";

/** A lead worth a pop-up: a buyer asking to buy now, or a very good match. */
export const HOT_SCORE = 80;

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
const SW_URL = "/leads-sw.js";

/** Show a pop-up. Desktop browsers: a plain Notification. Android Chrome refuses that ("Illegal constructor") and
 * only shows pop-ups through a service worker, so fall back to one there. `renotify` makes Windows sound and show
 * again when a pop-up with the same tag (the batch one) is replaced. */
async function show(title: string, body: string, tag: string, leadId: number | null, onOpen: (id: number) => void) {
  const options = { body, tag, renotify: true, data: { leadId } } as NotificationOptions;
  try {
    const n = new Notification(title, options);
    n.onclick = () => { window.focus(); if (leadId) onOpen(leadId); n.close(); };
    return;
  } catch { /* phones: only through the service worker */ }
  if (!("serviceWorker" in navigator)) return;
  const reg = (await navigator.serviceWorker.getRegistration(SW_URL)) ?? (await navigator.serviceWorker.register(SW_URL));
  await navigator.serviceWorker.ready;
  await reg.showNotification(title, options);
}

/**
 * Browser pop-ups for hot leads. Checks every 30 s, also while the tab is in the background. The website says which
 * leads became hot after the page was opened: new buyer requests (also from companies already in the list), leads
 * whose score reached the hot level, and hot leads approved from Review.
 */
export function useHotLeadAlerts(onOpen: (id: number) => void) {
  const [state, setState] = useState<State>(initial);
  const since = useRef<string | null>(null); // server time up to which alerts were already read
  const shown = useRef(new Set<string>());   // lead id + alert time: the same lead can pop up again for a new request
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

  // A click on a phone pop-up comes back from the service worker as a message.
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    const onMessage = (e: MessageEvent) => { if (e.data?.openLead) openRef.current(Number(e.data.openLead)); };
    navigator.serviceWorker.addEventListener("message", onMessage);
    return () => navigator.serviceWorker.removeEventListener("message", onMessage);
  }, []);

  useEffect(() => {
    if (state !== "on") return;
    let stopped = false;
    since.current = null; // alerts were off: start from now, don't pop up everything that came in meanwhile

    const check = async () => {
      try {
        if (since.current === null) {
          // Baseline: the server's time now. Nothing that became hot before this ever pops up.
          since.current = (await api.alerts()).now;
          return;
        }
        const hot: Company[] = [];
        let from = since.current;
        for (let page = 0; page * PAGE < MAX_PER_CHECK; page++) {
          const r = await api.alerts(from);
          hot.push(...r.items);
          if (!r.more || !r.items.length) { from = r.now; break; }
          from = r.items[r.items.length - 1].alert_at ?? r.now; // a big batch: read on from the last one
        }
        if (stopped) return;
        since.current = from;
        const fresh = hot.filter((c) => !shown.current.has(`${c.id}@${c.alert_at}`));
        fresh.forEach((c) => shown.current.add(`${c.id}@${c.alert_at}`));
        if (fresh.length === 1) {
          const c = fresh[0];
          await show(c.category === "active_demand" ? "🔥 New buyer request" : `🎯 New lead, score ${c.score}`,
            [c.name, c.country, c.products.slice(0, 3).join(", ")].filter(Boolean).join(" · "),
            `lead-${c.id}`, c.id, openRef.current);
        } else if (fresh.length > 1) {
          const demand = fresh.filter((c) => c.category === "active_demand").length;
          await show(`${fresh.length} new hot leads`,
            (demand ? `${demand} buyer request${demand > 1 ? "s" : ""}. ` : "") + fresh.slice(0, 3).map((c) => c.name).join(", "),
            "leads-batch", null, openRef.current);
        }
      } catch { /* offline or logged out: try again next time */ }
    };

    check();
    const t = setInterval(check, CHECK_MS);
    return () => { stopped = true; clearInterval(t); };
  }, [state]);

  return { state, toggle };
}
