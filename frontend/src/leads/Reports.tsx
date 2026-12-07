import { useEffect, useState } from "react";
import { api } from "./api";
import { CATEGORY_LABEL, ErrorBox, errMsg } from "./ui";

type Report = {
  total: number; verified_contact_rate: number | null; good_rate: number | null;
  by_category: Record<string, number>; by_status: Record<string, number>; by_country: Record<string, number>; by_source: Record<string, number>;
};

function Bars({ title, data, label }: { title: string; data: Record<string, number>; label?: (k: string) => string }) {
  const rows = Object.entries(data).sort((a, b) => b[1] - a[1]).slice(0, 12);
  const max = Math.max(1, ...rows.map((r) => r[1]));
  return (
    <div className="ld-card">
      <h3>{title}</h3>
      {!rows.length && <p className="ld-muted">No data yet.</p>}
      {rows.map(([k, v]) => (
        <div key={k} className="ld-bar-row">
          <span className="ld-bar-label">{label ? label(k) : k}</span>
          <span className="ld-bar"><span style={{ width: `${(v / max) * 100}%` }} /></span>
          <span className="ld-bar-value">{v}</span>
        </div>
      ))}
    </div>
  );
}

const pct = (x: number | null) => (x === null ? "—" : `${Math.round(x * 100)}%`);

export function Reports() {
  const [days, setDays] = useState(30);
  const [r, setR] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let current = true; // ignore the answer if the range changed meanwhile
    setError(null);
    api.reports(days).then((x) => current && setR(x as Report)).catch((e) => current && setError(errMsg(e)));
    return () => { current = false; };
  }, [days]);

  return (
    <section>
      <div className="ld-head">
        <div><h2>Reports</h2><p className="ld-muted">Which sources and countries bring good leads.</p></div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option><option value={365}>Last year</option>
        </select>
      </div>
      <ErrorBox error={error} />
      {r && (
        <>
          <div className="ld-stats">
            <div className="ld-stat"><span>{r.total}</span>New leads</div>
            <div className="ld-stat"><span>{pct(r.verified_contact_rate)}</span>With verified/likely contact</div>
            <div className="ld-stat"><span>{pct(r.good_rate)}</span>Marked good by sales</div>
          </div>
          <div className="ld-grid2">
            <Bars title="By list" data={r.by_category} label={(k) => CATEGORY_LABEL[k] || k} />
            <Bars title="By source" data={r.by_source} />
            <Bars title="By country" data={r.by_country} />
            <Bars title="By status" data={r.by_status} />
          </div>
        </>
      )}
    </section>
  );
}
