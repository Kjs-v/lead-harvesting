import { useEffect, useState } from "react";
import { api } from "./api";
import type { Run, Task } from "./types";
import { BUYER_TYPES, SOURCES } from "./types";
import { Empty, ErrorBox, errMsg, fmtDate, fromList, toList } from "./ui";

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
  exclude_keywords: [], sources: ["osm", "wikidata"], directory_urls: [], schedule_minutes: 1440, keep_rule: "all",
  keep_min_score: 70, min_score: 40, max_companies_per_run: 30, enabled: true,
};

function TaskForm({ initial, onSaved, onCancel }: { initial: Task; onSaved: () => void; onCancel: () => void }) {
  const [t, setT] = useState<Task>(initial);
  const [error, setError] = useState<string | null>(null);
  const set = (p: Partial<Task>) => setT((x) => ({ ...x, ...p }));
  const toggle = (key: "sources" | "buyer_types" | "units", v: string) =>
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
      <label>Name<input required value={t.name} onChange={(e) => set({ name: e.target.value })} placeholder="Wafer importers – West Africa" /></label>
      <label>Products (comma separated)<ListInput value={t.products} onChange={(v) => set({ products: v })} placeholder="wafers, biscuits, chocolate" /></label>
      <label>Countries (2-letter codes)<ListInput value={t.countries} onChange={(v) => set({ countries: v })} placeholder="NG, GH, CI, KE" /></label>
      {/* One city per line: "Lagos, Nigeria" is one place, so commas can't separate cities. */}
      <label>Cities for map search (one per line)
        <ListInput multiline rows={3} value={t.locations} onChange={(v) => set({ locations: v })} placeholder={"Lagos, Nigeria\nKano, Nigeria"} />
      </label>
      <label>Search languages<ListInput value={t.languages} onChange={(v) => set({ languages: v })} placeholder="en, fr, ar" /></label>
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

function Runs({ id }: { id: number }) {
  const [runs, setRuns] = useState<Run[] | null>(null);
  useEffect(() => { api.runs(id).then(setRuns).catch(() => setRuns([])); }, [id]);
  if (!runs) return <p className="ld-muted">Loading…</p>;
  if (!runs.length) return <p className="ld-muted">No runs yet.</p>;
  return (
    <table className="ld-table ld-small">
      <thead><tr><th>When</th><th>Source</th><th>Result</th><th>Found</th><th>New</th></tr></thead>
      <tbody>{runs.slice(0, 15).map((r) => (
        <tr key={r.id}><td>{fmtDate(r.started_at)}</td><td>{r.source}</td><td className={r.status === "failed" ? "ld-bad" : ""}>{r.status}{r.error ? `: ${r.error}` : ""}</td><td>{r.found}</td><td>{r.new_leads}</td></tr>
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
