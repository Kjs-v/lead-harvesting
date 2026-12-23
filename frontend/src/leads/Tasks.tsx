import { useEffect, useState } from "react";
import { api } from "./api";
import type { Run, Task } from "./types";
import { BUYER_TYPES, FAIRS, SOURCES } from "./types";
import { Empty, ErrorBox, errMsg, fmtDate, fromList, toList } from "./ui";
import { FAIR_MARKETS, fromFair } from "./fairMarkets";

/** Text box for a list. Shows exactly what was typed (commas, spaces, new lines) and passes the parsed list up. */
function ListInput({ value, onChange, multiline, ...rest }: {
  value: string[]; onChange: (v: string[]) => void; multiline?: boolean; placeholder?: string; rows?: number;
}) {
  const [text, setText] = useState(() => (multiline ? value.join("\n") : fromList(value)));
  const parse = (s: string) => (multiline ? s.split("\n").map((x) => x.trim()).filter(Boolean) : toList(s));
  const change = (s: string) => { setText(s); onChange(parse(s)); };
  return multiline
    ? <textarea {...rest} value={text} onChange={(e) => change(e.target.value)} />
    : <input {...rest} value={text} onChange={(e) => change(e.target.value)} />;
}

const EMPTY: Task = {
  name: "", products: [], units: [], locations: [], countries: [], buyer_types: [], languages: ["en"], keywords: [],
  exclude_keywords: [], sources: ["osm", "wikidata"], directory_urls: [], feed_urls: [], fairs: [], schedule_minutes: 1440, keep_rule: "all",
  keep_min_score: 70, min_score: 40, max_companies_per_run: 30, enabled: true,
};

function TaskForm({ initial, onSaved, onCancel }: { initial: Task; onSaved: () => void; onCancel: () => void }) {
  const [t, setT] = useState<Task>({ ...initial, fairs: initial.fairs || [] });
  const [error, setError] = useState<string | null>(null);
  const [filled, setFilled] = useState(0); // bumps when a fair fills the form, so the list boxes show the new values
  const set = (p: Partial<Task>) => setT((x) => ({ ...x, ...p }));
  const toggle = (key: "sources" | "buyer_types" | "units" | "fairs", v: string) =>
    set({ [key]: (t[key] as string[]).includes(v) ? (t[key] as string[]).filter((x) => x !== v) : [...(t[key] as string[]), v] } as Partial<Task>);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      setError(null);
      const body = { ...t, countries: t.countries.map((c) => c.toUpperCase()), languages: t.languages.map((l) => l.toLowerCase()) };
      if (t.id) await api.updateTask(t.id, body);
      else await api.createTask(body);
      onSaved();
    } catch (err) {
      setError(errMsg(err));
    }
  }

  return (
    <form className="ld-card ld-form" onSubmit={save}>
      <h3>{t.id ? "Edit search task" : "New search task"}</h3>
      <ErrorBox error={error} />
      {!t.id && (
        <label>Start from a fair (optional)
          <select value="" onChange={(e) => {
            const m = FAIR_MARKETS.find((x) => x.id === e.target.value);
            if (m) { set(fromFair(m)); setFilled((n) => n + 1); }
          }}>
            <option value="">Pick a fair to fill in its markets…</option>
            {FAIR_MARKETS.map((m) => <option key={m.id} value={m.id}>{m.label} ({m.when})</option>)}
          </select>
          <span className="ld-muted">Finds importers, distributors and supermarket chains in the countries around the fair: the kind of buyers who
            visit it. Fairs never publish their visitors, so the agent looks for these companies on the open web. Add your products below.</span>
        </label>
      )}
      <label>Name<input required value={t.name} onChange={(e) => set({ name: e.target.value })} placeholder="Wafer importers – West Africa" /></label>
      <label>Products (comma separated)<ListInput value={t.products} onChange={(v) => set({ products: v })} placeholder="wafers, biscuits, chocolate" /></label>
      <label>Countries (2-letter codes)<ListInput key={`countries-${filled}`} value={t.countries} onChange={(v) => set({ countries: v })} placeholder="NG, GH, CI, KE" /></label>
      {/* One city per line: "Lagos, Nigeria" is one place, so commas can't separate cities. */}
      <label>Cities for map search (one per line)
        <ListInput multiline rows={3} value={t.locations} onChange={(v) => set({ locations: v })} placeholder={"Lagos, Nigeria\nKano, Nigeria"} />
      </label>
      <label>Search languages<ListInput key={`languages-${filled}`} value={t.languages} onChange={(v) => set({ languages: v })} placeholder="en, fr, ar" /></label>
      <fieldset><legend>Unit</legend>
        {["unit1", "unit2"].map((u) => <label key={u} className="ld-check"><input type="checkbox" checked={t.units.includes(u as "unit1")} onChange={() => toggle("units", u)} /> {u === "unit1" ? "Unit 1 (stick packs, coffee, beverages)" : "Unit 2 (biscuits, wafers, chocolate, cakes)"}</label>)}
      </fieldset>
      <fieldset><legend>Buyer types</legend>
        {BUYER_TYPES.filter((b) => b !== "other").map((b) => <label key={b} className="ld-check"><input type="checkbox" checked={t.buyer_types.includes(b)} onChange={() => toggle("buyer_types", b)} /> {b.replace("_", " ")}</label>)}
      </fieldset>
      <fieldset><legend>Sources</legend>
        {SOURCES.map((s) => <label key={s.id} className="ld-check"><input type="checkbox" checked={t.sources.includes(s.id)} onChange={() => toggle("sources", s.id)} /> {s.label}</label>)}
      </fieldset>
      {t.sources.includes("directory_pages") && (
        <label>Directory page URLs (one per line)
          <ListInput multiline rows={3} value={t.directory_urls} onChange={(v) => set({ directory_urls: v })} placeholder="https://… list of importers (HTML or PDF)" />
        </label>
      )}
      {t.sources.includes("news_feeds") && (
        <label>Feed links, RSS or Atom (one per line)
          <ListInput multiline rows={3} value={t.feed_urls} onChange={(v) => set({ feed_urls: v })} placeholder="RSS / Atom feed of a tender portal, buy-lead site or trade news site (not Google Alerts: Google closes it to programs)" />
          <span className="ld-muted">Only items that mention the products above and ask to buy, or are tenders, become leads.</span>
        </label>
      )}
      {t.sources.includes("trade_fairs") && (
        <fieldset><legend>Trade fairs</legend>
          {FAIRS.map((f) => <label key={f.id} className="ld-check"><input type="checkbox" checked={(t.fairs || []).includes(f.id)} onChange={() => toggle("fairs", f.id)} /> {f.label}</label>)}
          <span className="ld-muted">The agent reads each fair's exhibitor list for the products above (and importers, distributors), in the countries above. Most exhibitors are manufacturers: those are left out as competitors unless the task asks for brands or manufacturers.</span>
        </fieldset>
      )}
      <label>Must mention (optional keywords)<ListInput value={t.keywords} onChange={(v) => set({ keywords: v })} /></label>
      <label>Exclude words<ListInput value={t.exclude_keywords} onChange={(v) => set({ exclude_keywords: v })} placeholder="job, vacancy, recipe" /></label>
      <div className="ld-grid2">
        <label>Run every (hours)<input type="number" min={1} max={720} value={t.schedule_minutes / 60} onChange={(e) => set({ schedule_minutes: Math.round(Number(e.target.value) * 60) })} /></label>
        <label>Max companies per run<input type="number" min={1} max={200} value={t.max_companies_per_run} onChange={(e) => set({ max_companies_per_run: Number(e.target.value) })} /></label>
        <label>Review below score<input type="number" min={0} max={100} value={t.min_score} onChange={(e) => set({ min_score: Number(e.target.value) })} /></label>
        <label>Leads without contact
          <select value={t.keep_rule} onChange={(e) => set({ keep_rule: e.target.value as Task["keep_rule"] })}>
            <option value="all">Keep all (Needs contact list)</option>
            <option value="contact_only">Drop them</option>
            <option value="min_score">Keep only if score ≥ …</option>
          </select>
        </label>
        {t.keep_rule === "min_score" && <label>Keep if score ≥<input type="number" min={0} max={100} value={t.keep_min_score} onChange={(e) => set({ keep_min_score: Number(e.target.value) })} /></label>}
      </div>
      <label className="ld-check"><input type="checkbox" checked={t.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Enabled</label>
      <div className="ld-row"><button className="ld-primary" type="submit">Save</button><button type="button" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

const DROP_LABELS: Record<string, string> = {
  already_checked: "already checked in the last 30 days", next_run: "left for the next run", duplicate: "found twice",
  same_company: "same company (e.g. another store of a chain)", blocked: "on the block list", junk_site: "not a company site",
  site_unreadable: "website could not be read", product_not_found: "product not mentioned on their site",
  competitor: "manufacturer (competitor)", excluded_keyword: "excluded word", error: "error",
};
const SENT_LABELS: Record<string, string> = {
  added: "new in the lists", review: "new, in the Review queue", merged: "already in Leads (merged)", seen: "already sent",
  suppressed: "opted out", blocked: "on the block list", skipped: "not kept (task's keep rule)", waiting: "waiting to be sent",
  error: "could not be saved",
};
const counts = (m: Record<string, number> | undefined, labels: Record<string, string>) =>
  Object.entries(m ?? {}).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${labels[k] ?? k.replace(/_/g, " ")}`).join(" · ");

/** Why a run gave the leads it did: notes from the source, what was sent, what was dropped and why. */
export function RunDetails({ run }: { run: Run }) {
  const d = run.details;
  if (!d) return null;
  const sent = counts(d.sent, SENT_LABELS);
  const dropped = counts(d.dropped, DROP_LABELS);
  return (
    <div className="ld-run-why">
      {d.notes?.map((n, i) => <p key={i} className="ld-muted">{n}</p>)}
      {sent && <p><b>Sent:</b> {sent}</p>}
      {dropped && <p><b>Dropped:</b> {dropped}</p>}
    </div>
  );
}

function Runs({ id }: { id: number }) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  useEffect(() => { api.runs(id).then(setRuns).catch(() => setRuns([])); }, [id]);
  if (!runs) return <p className="ld-muted">Loading…</p>;
  if (!runs.length) return <p className="ld-muted">No runs yet.</p>;
  return (
    <table className="ld-table ld-small ld-runs">
      <thead><tr><th>When</th><th>Source</th><th>Found</th><th>New</th><th>Result and why</th></tr></thead>
      <tbody>{runs.slice(0, 15).map((r) => (
        <tr key={r.id}><td>{fmtDate(r.started_at)}</td><td>{r.source}</td><td>{r.found}</td><td>{r.new_leads}</td>
          <td><span className={r.status === "failed" ? "ld-bad" : ""}>{r.status}{r.error ? `: ${r.error}` : ""}</span><RunDetails run={r} /></td></tr>
      ))}</tbody>
    </table>
  );
}

export function Tasks() {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [editing, setEditing] = useState<Task | null>(null);
  const [formKey, setFormKey] = useState(0); // new form state each time Edit/New is clicked
  const startEdit = (t: Task) => { setEditing(t); setFormKey((k) => k + 1); };
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.tasks().then(setTasks).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, []);

  const act = (fn: () => Promise<unknown>) => fn().then(load).catch((e) => setError(errMsg(e)));

  return (
    <section>
      <div className="ld-head">
        <div><h2>Search tasks</h2><p className="ld-muted">Tell the agent who to look for. It runs each task on its schedule.</p></div>
        <button className="ld-primary" onClick={() => startEdit({ ...EMPTY })}>New task</button>
      </div>
      <ErrorBox error={error} />
      {editing && <TaskForm key={formKey} initial={editing} onCancel={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />}
      {tasks && !tasks.length && !editing && <Empty>No search tasks yet. Create one, for example “Wafer importers in Nigeria”.</Empty>}
      {tasks?.map((t) => (
        <div key={t.id} className="ld-card">
          <div className="ld-head">
            <div>
              <strong>{t.name}</strong> {!t.enabled && <span className="ld-badge">Paused</span>}
              <div className="ld-muted">
                {t.products.join(", ") || "any product"} · {t.countries.join(", ") || "any country"} · {t.sources.join(", ")} · every {Math.round(t.schedule_minutes / 60)} h
              </div>
              <div className="ld-muted">Last run {fmtDate(t.last_run_at)} · next {fmtDate(t.next_run_at)}</div>
            </div>
            <div className="ld-row">
              <button onClick={() => act(() => api.runTask(t.id!))}>Run now</button>
              <button onClick={() => startEdit(t)}>Edit</button>
              <button onClick={() => setOpen(open === t.id ? null : t.id!)}>{open === t.id ? "Hide runs" : "Runs"}</button>
              <button className="ld-danger" onClick={() => act(() => api.deleteTask(t.id!))}>Delete</button>
            </div>
          </div>
          {open === t.id && <Runs id={t.id!} />}
        </div>
      ))}
    </section>
  );
}
