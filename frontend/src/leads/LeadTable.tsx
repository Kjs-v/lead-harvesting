import { useCallback, useEffect, useRef, useState } from "react";
import { api, downloadCsv, type LeadFilters } from "./api";
import { PortalTag, portalSummary } from "./portal";
import type { Company, PortalState } from "./types";
import { STATUSES } from "./types";
import { BadgePill, DepartmentTag, Empty, ErrorBox, ScoreChip, StatusPill, bestFirst, errMsg, fmtDay, fmtMonth, fmtTime, STATUS_LABEL } from "./ui";

const PAGE = 50;
const TOGGLES = [
  ["verified_only", "Email or phone checked"], ["has_purchasing", "Has a buyer / purchasing contact"],
  ["has_management", "Has the owner or MD's name"], ["follow_up_due", "Follow-up is due"],
] as const;

// Dates are the user's own calendar days; the server gets the exact start and end instants.
const pad = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const dayOf = (s: string, add = 0) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d + add); };
const PRESETS: Record<string, [number, number]> = { today: [0, 0], yesterday: [-1, -1], "7d": [-6, 0], "30d": [-29, 0] };

type Found = { preset: string; from: string; to: string; fromTime: string; toTime: string };

/** "2026-12-17" + "09:30" -> that moment in the user's own time. */
function at(day: string, time: string): Date {
  const d = dayOf(day);
  const [h, m] = time.split(":").map(Number);
  d.setHours(h || 0, m || 0, 0, 0);
  return d;
}

function foundRange(r: Found): { found_from?: string; found_to?: string } {
  let { from, to } = r;
  if (PRESETS[r.preset]) {
    const today = ymd(new Date());
    from = ymd(dayOf(today, PRESETS[r.preset][0]));
    to = ymd(dayOf(today, PRESETS[r.preset][1]));
  } else if (r.preset !== "custom") {
    return {};
  }
  const custom = r.preset === "custom";
  const start = from ? (custom && r.fromTime ? at(from, r.fromTime) : dayOf(from)) : undefined;
  // The end is exclusive: "to 18:00" keeps leads found up to 18:00:59; no time = the whole "to" day.
  const end = to ? (custom && r.toTime ? new Date(at(to, r.toTime).getTime() + 60_000) : dayOf(to, 1)) : undefined;
  return { found_from: start?.toISOString(), found_to: end?.toISOString() };
}

/** "17 Dec 2026, 09:00 → 17 Dec 2026, 18:00" for the line under the filters. */
function rangeText(r: Found): string {
  const { found_from, found_to } = foundRange(r);
  if (!found_from && !found_to) return "";
  const show = (d: Date) => d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const start = found_from ? show(new Date(found_from)) : "the start";
  const end = found_to ? show(new Date(new Date(found_to).getTime() - 60_000)) : "now";
  return `${start} → ${end}`;
}

export function LeadTable({ base, onOpen, refreshKey, title, hint }: {
  base: LeadFilters; onOpen: (id: number) => void; refreshKey: number; title: string; hint: string;
}) {
  const [f, setF] = useState<LeadFilters>({ sort: "score" });
  const [data, setData] = useState<{ total: number; items: Company[] } | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found>({ preset: "", from: "", to: "", fromTime: "", toTime: "" });
  // "Today" / "Last 7 days" are turned into dates inside load, at request time, so a tab left open past midnight moves on.
  const choice = { ...f, found, ...base, offset };
  const latest = useRef(0); // only the newest request may update the table
  const [picked, setPicked] = useState<Set<number>>(new Set()); // ticked rows (Send to portal)
  const [portal, setPortal] = useState<Record<string, PortalState>>({}); // what the portal said, for rows on screen
  const [portalMsg, setPortalMsg] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const r = await api.leads({ ...f, ...foundRange(found), ...base, offset, limit: PAGE });
      if (mine !== latest.current) return;
      setError(null);
      setData(r);
      const onPage = new Set(r.items.map((c) => c.id));
      setPicked((p) => new Set([...p].filter((id) => onPage.has(id)))); // ticks only for rows still on screen
      if (r.items.length) api.portalState(r.items.map((c) => c.id)).then((s) => mine === latest.current && setPortal(s.items), () => {});
    } catch (e) {
      if (mine === latest.current) setError(errMsg(e));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(choice), refreshKey]);

  useEffect(() => {
    const t = setTimeout(load, 250);
    return () => clearTimeout(t);
  }, [load]);

  // Auto-refresh: reload every minute while the page is visible, and at once when the user comes back to it.
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    const tick = () => { if (!document.hidden) loadRef.current(); };
    const t = setInterval(tick, 60_000);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", tick); };
  }, []);

  const set = (patch: LeadFilters) => {
    setOffset(0);
    setF((x) => ({ ...x, ...patch }));
  };
  // Filters behind "More filters": how many are in use, so a hidden filter is never a surprise.
  const [more, setMore] = useState(false);
  const extra = [f.unit, f.status, f.min_score !== undefined, f.sort !== "score", ...TOGGLES.map(([k]) => f[k])].filter(Boolean).length;
  const clearAll = () => {
    setOffset(0);
    setF({ sort: "score" });
    setFound({ preset: "", from: "", to: "", fromTime: "", toTime: "" });
  };
  const setFoundPart = (patch: Partial<Found>) => {
    setOffset(0);
    setFound((x) => ({ ...x, ...patch }));
  };

  return (
    <section>
      <div className="ld-head">
        <div>
          <h2>{title}</h2>
          <p className="ld-muted">{hint} Click any lead to see its contacts and update it.</p>
        </div>
        <button onClick={() => downloadCsv({ ...f, ...foundRange(found), ...base }).catch((e) => setError(errMsg(e)))} className="ld-primary" title="Download the leads you see (same filters) as a file Excel can open">⬇ Export to Excel (CSV)</button>
      </div>
      <div className="ld-filters">
        <label>Search<input type="search" placeholder="Company, email, product…" value={f.q ?? ""} onChange={(e) => set({ q: e.target.value })} /></label>
        <label>Country<input placeholder="e.g. AE" title="2-letter country code: AE, NG, SA, GB…" maxLength={2} value={f.country ?? ""}
          onChange={(e) => set({ country: e.target.value.toUpperCase() })} /></label>
        <label>Product<input placeholder="e.g. wafers" value={f.product ?? ""} onChange={(e) => set({ product: e.target.value })} /></label>
        <label>Date found
          <select value={found.preset} onChange={(e) => setFoundPart({ preset: e.target.value })}>
            <option value="">Any time</option><option value="today">Today</option><option value="yesterday">Yesterday</option>
            <option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="custom">Pick dates and times…</option>
          </select>
        </label>
        <div className="ld-filter-actions">
          <button type="button" className={`ld-more${more ? " open" : ""}`} aria-expanded={more} onClick={() => setMore((x) => !x)}>
            {more ? "Fewer filters ▴" : `More filters${extra ? ` (${extra})` : ""} ▾`}
          </button>
          {(extra > 0 || f.q || f.country || f.product || found.preset) && (
            <button type="button" className="ld-clear" onClick={clearAll}>Clear all</button>
          )}
        </div>
        {found.preset === "custom" && (
          <div className="ld-range" role="group" aria-label="Found between">
            <label>From<input type="date" value={found.from} max={found.to || undefined} onChange={(e) => setFoundPart({ from: e.target.value })} /></label>
            <label>From time<input type="time" value={found.fromTime} onChange={(e) => setFoundPart({ fromTime: e.target.value })} /></label>
            <span className="ld-range-arrow" aria-hidden="true">→</span>
            <label>To<input type="date" value={found.to} min={found.from || undefined} onChange={(e) => setFoundPart({ to: e.target.value })} /></label>
            <label>To time<input type="time" value={found.toTime} onChange={(e) => setFoundPart({ toTime: e.target.value })} /></label>
          </div>
        )}
        {more && (
          <div className="ld-more-panel">
            <label>Unit
              <select value={f.unit ?? ""} onChange={(e) => set({ unit: e.target.value })}>
                <option value="">All</option><option value="unit1">Unit 1</option><option value="unit2">Unit 2</option>
              </select>
            </label>
            <label>Sales status
              <select value={f.status ?? ""} onChange={(e) => set({ status: e.target.value })}>
                <option value="">All</option>
                {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
              </select>
            </label>
            <label title="Score is 0–100: how well the company fits as a buyer. 70+ is a strong lead.">Score at least
              <input type="number" min={0} max={100} placeholder="0–100" value={f.min_score ?? ""}
                onChange={(e) => set({ min_score: e.target.value ? Number(e.target.value) : undefined })} />
            </label>
            <label>Sort by
              <select value={f.sort} onChange={(e) => set({ sort: e.target.value })}>
                <option value="score">Best leads first</option><option value="newest">Newest first</option><option value="follow_up">Follow-up date</option>
              </select>
            </label>
            <div className="ld-toggles" role="group" aria-label="Only show leads that">
              {TOGGLES.map(([key, label]) => (
                <label key={key} className={`ld-toggle${f[key] ? " on" : ""}`}>
                  <input type="checkbox" checked={!!f[key]} onChange={(e) => set({ [key]: e.target.checked })} /> {label}
                </label>
              ))}
            </div>
          </div>
        )}
        {rangeText(found) && <p className="ld-range-text">Showing and exporting leads found <strong>{rangeText(found)}</strong> (your time)</p>}
      </div>
      <ErrorBox error={error} />
      {data && data.total === 0 && <Empty>No leads here yet. Add or run a search task to start finding buyers.</Empty>}
      {data && data.total > 0 && (
        <>
          {(picked.size > 0 || portalMsg) && (
            <div className="ld-pick-bar" role="region" aria-label="Ticked leads">
              {picked.size > 0 && <strong>{picked.size} ticked</strong>}
              {picked.size > 0 && (
                <button className="ld-primary" disabled={sending} onClick={async () => {
                  setSending(true);
                  try {
                    const r = await api.sendToPortal([...picked]);
                    setPortalMsg(portalSummary(r.results, r.on));
                    setPicked(new Set());
                    load();
                  } catch (e) {
                    setError(errMsg(e));
                  } finally {
                    setSending(false);
                  }
                }}>{sending ? "Sending…" : "Send to portal"}</button>
              )}
              {picked.size > 0 && <button onClick={() => setPicked(new Set())}>Clear ticks</button>}
              {portalMsg && <span className="ld-muted" role="status">{portalMsg}</span>}
            </div>
          )}
          <div className="ld-table-wrap">
            <table className="ld-table ld-leads">
              <thead>
                <tr><th className="ld-cell-tick">
                  <input type="checkbox" aria-label="Tick every lead on this page"
                    checked={data.items.length > 0 && data.items.every((c) => picked.has(c.id))}
                    onChange={(e) => setPicked(e.target.checked ? new Set(data.items.map((c) => c.id)) : new Set())} />
                </th><th title="0–100: how well the company fits as a buyer. 70+ is a strong lead.">Score</th><th>Company</th><th>Country</th><th>Type</th><th>Products</th><th>Contact</th><th>Status</th><th>Date found</th></tr>
              </thead>
              <tbody>
                {data.items.map((c) => {
                  const live = bestFirst(c.contacts.filter((x) => !x.dead_reason));
                  const boss = live.find((x) => x.department === "management" && x.name);
                  const email = live.find((x) => x.email);
                  const phone = live.find((x) => x.phone_e164);
                  return (
                    <tr key={c.id} onClick={() => onOpen(c.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onOpen(c.id)}>
                      <td className="ld-cell-tick" onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" aria-label={`Tick ${c.name}`} checked={picked.has(c.id)}
                          onChange={(e) => setPicked((p) => { const n = new Set(p); if (e.target.checked) n.add(c.id); else n.delete(c.id); return n; })} />
                      </td>
                      <td className="ld-cell-score"><ScoreChip score={c.score} /></td>
                      <td className="ld-cell-company">
                        <strong>{c.name}</strong>
                        <div className="ld-muted">{c.domain || c.city || ""}{c.possible_duplicate_of ? " · possible duplicate" : ""}</div>
                      </td>
                      <td data-label="Country">{c.country || "—"}</td>
                      <td data-label="Type">{c.buyer_type?.replace("_", " ") || "—"}</td>
                      <td data-label="Products">{c.products.slice(0, 3).join(", ") || "—"}{c.units.length ? <div className="ld-muted">{c.units.join(", ")}</div> : null}</td>
                      <td data-label="Contact" className="ld-cell-contact">
                        {email && <div>{email.email} <BadgePill badge={email.email_badge} /> <DepartmentTag department={email.department} /></div>}
                        {phone && <div>{phone.phone_e164} <BadgePill badge={phone.phone_badge} />{phone.whatsapp ? " · WhatsApp" : ""}</div>}
                        {!email && !phone && <span className="ld-muted">No contact yet</span>}
                        {boss && <div className="ld-muted">{boss.name}{boss.role ? ` · ${boss.role}` : ""}</div>}
                      </td>
                      <td data-label="Status">
                        <StatusPill status={c.status} />
                        <PortalTag state={portal[String(c.id)]} />
                        {c.nurture_until ? <div className="ld-muted ld-nowrap" title={`Nurture until ${c.nurture_until}`}>Nurture → {fmtMonth(c.nurture_until)}</div> : null}
                      </td>
                      <td data-label="Found" className="ld-nowrap">{fmtDay(c.created_at)}<div className="ld-muted">{fmtTime(c.created_at)}</div></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="ld-pager">
            <span className="ld-muted">{offset + 1}–{offset + data.items.length} of {data.total}</span>
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
            <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
          </div>
        </>
      )}
    </section>
  );
}
