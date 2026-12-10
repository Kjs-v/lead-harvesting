import { useCallback, useEffect, useState } from "react";
import { HOT_SCORE, useHotLeadAlerts } from "./alerts";
import { api } from "./api";
import { BlockList } from "./BlockList";
import { LeadDetail } from "./LeadDetail";
import { LeadTable } from "./LeadTable";
import { Reports } from "./Reports";
import { Tasks } from "./Tasks";
import "./leads.css";

const TABS = [
  { id: "active", label: "🔥 Active demand" },
  { id: "prospects", label: "🎯 Prospects" },
  { id: "needs", label: "📭 Needs contact" },
  { id: "review", label: "Review queue" },
  { id: "tasks", label: "Search tasks" },
  { id: "block", label: "Block list" },
  { id: "reports", label: "Reports" },
] as const;
type TabId = (typeof TABS)[number]["id"];

/** The whole Leads section. Mount it on an admin route of the main site, e.g. /admin/leads. */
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
        <h1>Leads</h1>
        <span className={`ld-agent ${agent?.online ? "on" : "off"}`} title={agent?.last_heartbeat ? `Last seen ${new Date(agent.last_heartbeat).toLocaleString()}` : "Never seen"}>
          Agent {agent?.online ? "online" : "offline"}{agent?.version ? ` · v${agent.version}` : ""}
        </span>
        <button className={`ld-alerts ${alerts.state}`} onClick={alerts.toggle} disabled={alerts.state === "unsupported" || alerts.state === "blocked"}
          title={alerts.state === "blocked" ? "Pop-ups are blocked for this site. Allow notifications in the browser's site settings."
            : `Pop-up on this computer for buyer requests and leads scoring ${HOT_SCORE}+`}>
          {alerts.state === "on" ? "🔔 Alerts on" : alerts.state === "blocked" ? "🔕 Alerts blocked" : alerts.state === "unsupported" ? "🔕 No alerts in this browser" : "🔕 Turn on alerts"}
        </button>
      </header>
      <nav className="ld-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>{t.label}</button>
        ))}
      </nav>
      <main>
        {tab === "active" && <LeadTable key="a" base={{ category: "active_demand" }} onOpen={setOpenId} refreshKey={refresh} title="Active demand" hint="Buyers asking to buy now, and tenders. Contact these first." />}
        {tab === "prospects" && <LeadTable key="p" base={{ category: "prospect" }} onOpen={setOpenId} refreshKey={refresh} title="Prospects" hint="Companies that fit your buyer profile and have a contact." />}
        {tab === "needs" && <LeadTable key="n" base={{ category: "needs_contact" }} onOpen={setOpenId} refreshKey={refresh} title="Needs contact" hint="Good-fit companies without a public email or phone yet. The agent retries every 30 days." />}
        {tab === "review" && <LeadTable key="r" base={{ in_review: true }} onOpen={setOpenId} refreshKey={refresh} title="Review queue" hint="Low-score leads and possible duplicates. Approve, merge or reject." />}
        {tab === "tasks" && <Tasks />}
        {tab === "block" && <BlockList />}
        {tab === "reports" && <Reports />}
      </main>
      {openId !== null && <LeadDetail id={openId} onClose={close} onChanged={bump} />}
    </div>
  );
}
