import { Fragment, useCallback, useEffect, useState } from "react";
import { HOT_SCORE, useHotLeadAlerts } from "./alerts";
import { api, type LeadFilters } from "./api";
import { BlockList } from "./BlockList";
import { FairContacts } from "./FairContacts";
import { LeadDetail } from "./LeadDetail";
import { LeadTable } from "./LeadTable";
import { Reports } from "./Reports";
import { Tasks } from "./Tasks";
import "./leads.css";

const TABS = [
  { id: "active", label: "🔥 Active demand" },
  { id: "prospects", label: "🎯 Prospects" },
  { id: "needs", label: "📭 Needs contact" },
  { id: "review", label: "✅ Review queue" },
  { id: "tasks", label: "🔎 Search tasks" },
  { id: "fair", label: "🤝 Fair contacts" },
  { id: "block", label: "🚫 Block list" },
  { id: "reports", label: "📊 Reports" },
] as const;
type TabId = (typeof TABS)[number]["id"];

// How many leads each list holds, shown on its tab.
const COUNTED: Partial<Record<TabId, LeadFilters>> = {
  active: { category: "active_demand" }, prospects: { category: "prospect" }, needs: { category: "needs_contact" },
  review: { in_review: true },
};

function useTabCounts(refresh: number) {
  const [counts, setCounts] = useState<Partial<Record<TabId, number>>>({});
  useEffect(() => {
    let current = true;
    const load = () => Promise.all(Object.entries(COUNTED).map(async ([id, f]) =>
      [id, (await api.leads({ ...f, limit: 1 })).total] as const))
      .then((pairs) => current && setCounts(Object.fromEntries(pairs)))
      .catch(() => { /* counts are a nicety: leave the old ones */ });
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => { current = false; clearInterval(t); };
  }, [refresh]);
  return counts;
}

/** The whole Leads section. Mount it on an admin route of the main site, e.g. /admin/leads. */
const HELP_KEY = "kjs-leads-help-closed";

/** A short guide for new users. Closed once, it stays closed on this computer; "How it works" opens it again. */
function HowItWorks() {
  const [open, setOpen] = useState(() => { try { return localStorage.getItem(HELP_KEY) !== "1"; } catch { return true; } });
  const close = () => { setOpen(false); try { localStorage.setItem(HELP_KEY, "1"); } catch { /* ignore */ } };
  if (!open) {
    return <button type="button" className="ld-help-open" onClick={() => setOpen(true)}>❓ How it works</button>;
  }
  return (
    <aside className="ld-help" aria-label="How it works">
      <ol>
        <li><strong>🔥 Active demand</strong>: buyers asking to buy right now. Call or email these first.</li>
        <li><strong>🎯 Prospects</strong>: companies that fit as buyers and have a contact. Work down the list, best score first.</li>
        <li><strong>Click a lead</strong> to see its email, phone and WhatsApp, then set its status (Contacted, Sample sent…) and a follow-up date.</li>
        <li><strong>⬇ Export to Excel</strong> downloads the leads you see, with the same filters.</li>
      </ol>
      <p className="ld-muted">New leads come in by themselves while the agent is online. Managers set what to look for under 🔎 Search tasks.</p>
      <button type="button" className="ld-help-close" onClick={close} aria-label="Close the guide">Got it</button>
    </aside>
  );
}

export function LeadsApp() {
  const [tab, setTab] = useState<TabId>(() => {
    let saved: string | null = null;
    try { saved = sessionStorage.getItem("leads_tab"); } catch { /* storage blocked */ }
    return TABS.some((t) => t.id === saved) ? (saved as TabId) : "active";
  });
  const [openId, setOpenId] = useState<number | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [agent, setAgent] = useState<{ online: boolean; last_heartbeat: string | null; version: string | null } | null>(null);
  const bump = useCallback(() => setRefresh((x) => x + 1), []);
  const close = useCallback(() => setOpenId(null), []);
  const alerts = useHotLeadAlerts(setOpenId);
  const counts = useTabCounts(refresh);

  useEffect(() => {
    try { sessionStorage.setItem("leads_tab", tab); } catch { /* storage may be blocked */ }
  }, [tab]);
  useEffect(() => {
    const check = () => api.agentStatus().then(setAgent).catch(() => setAgent(null));
    check();
    const t = setInterval(check, 60_000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="ld-app">
      <header className="ld-top">
        <h1><span className="ld-logo" aria-hidden="true">K</span>Leads</h1>
        <span className={`ld-agent ${agent?.online ? "on" : "off"}`} title={`The agent is the program that finds new leads. ${agent?.online ? "It is running." : "It is not running: no new leads come in until it is started again."} `
            + (agent?.last_heartbeat ? `Last seen ${new Date(agent.last_heartbeat).toLocaleString()}` : "Never seen")}>
          Agent {agent?.online ? "online" : "offline"}{agent?.version ? ` · v${agent.version}` : ""}
        </span>
        <button className={`ld-alerts ${alerts.state}`} onClick={alerts.toggle} disabled={alerts.state === "unsupported" || alerts.state === "blocked"}
          title={alerts.state === "blocked" ? "Pop-ups are blocked for this site. Allow notifications in the browser's site settings."
            : `Pop-up on this computer for buyer requests and leads scoring ${HOT_SCORE}+`}>
          {alerts.state === "on" ? "🔔 Alerts on" : alerts.state === "blocked" ? "🔕 Alerts blocked" : alerts.state === "unsupported" ? "🔕 No alerts in this browser" : "🔕 Turn on alerts"}
        </button>
      </header>
      <nav className="ld-tabs" role="tablist">
        {TABS.map((t) => (<Fragment key={t.id}>
          {t.id === "tasks" && <span className="ld-tab-sep" aria-hidden="true" />}
          <button role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
            {t.label}
            {counts[t.id] !== undefined && <span className="ld-count" aria-label={`${counts[t.id]} leads`}>{counts[t.id]}</span>}
          </button>
        </Fragment>))}
      </nav>
      <main>
        <HowItWorks />
        {tab === "active" && <LeadTable key="a" base={{ category: "active_demand" }} onOpen={setOpenId} refreshKey={refresh} title="Active demand" hint="Buyers asking to buy now, and tenders. Contact these first." />}
        {tab === "prospects" && <LeadTable key="p" base={{ category: "prospect" }} onOpen={setOpenId} refreshKey={refresh} title="Prospects" hint="Companies that fit your buyer profile and have a contact." />}
        {tab === "needs" && <LeadTable key="n" base={{ category: "needs_contact" }} onOpen={setOpenId} refreshKey={refresh} title="Needs contact" hint="Good-fit companies without a public email or phone yet. The agent retries every 30 days." />}
        {tab === "review" && <LeadTable key="r" base={{ in_review: true }} onOpen={setOpenId} refreshKey={refresh} title="Review queue" hint="Low-score leads and possible duplicates. Approve, merge or reject." />}
        {tab === "tasks" && <Tasks />}
        {tab === "fair" && <FairContacts onImported={bump} />}
        {tab === "block" && <BlockList />}
        {tab === "reports" && <Reports />}
      </main>
      {openId !== null && <LeadDetail id={openId} onClose={close} onChanged={bump} />}
    </div>
  );
}
