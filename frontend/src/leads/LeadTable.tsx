import { useCallback, useEffect, useRef, useState } from "react";
import { api, downloadCsv, type LeadFilters } from "./api";
import type { Company } from "./types";
import { STATUSES } from "./types";
import { BadgePill, Empty, ErrorBox, ScoreChip, errMsg } from "./ui";

const PAGE = 50;

export function LeadTable({ base, onOpen, refreshKey, title, hint }: {
  base: LeadFilters; onOpen: (id: number) => void; refreshKey: number; title: string; hint: string;
}) {
  const [f, setF] = useState<LeadFilters>({ sort: "score" });
  const [data, setData] = useState<{ total: number; items: Company[] } | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const filters = { ...f, ...base, offset, limit: PAGE };
  const latest = useRef(0); // only the newest request may update the table

  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const r = await api.leads(filters);
      if (mine !== latest.current) return;
      setError(null);
      setData(r);
    } catch (e) {
      if (mine === latest.current) setError(errMsg(e));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(filters), refreshKey]);

  useEffect(() => {
    const t = setTimeout(load, 250);
    return () => clearTimeout(t);
  }, [load]);

  const set = (patch: LeadFilters) => {
    setOffset(0);
    setF((x) => ({ ...x, ...patch }));
  };

  return (
    <section>
      <div className="ld-head">
        <div>
          <h2>{title}</h2>
          <p className="ld-muted">{hint}</p>
        </div>
        <button onClick={() => downloadCsv({ ...f, ...base }).catch((e) => setError(errMsg(e)))}>Export to Excel (CSV)</button>
      </div>
      <div className="ld-filters">
        <label>Search<input type="search" placeholder="Company, email, product…" onChange={(e) => set({ q: e.target.value })} /></label>
        <label>Country<input placeholder="NG" maxLength={2} onChange={(e) => set({ country: e.target.value.toUpperCase() })} /></label>
        <label>Unit
          <select onChange={(e) => set({ unit: e.target.value })}>
            <option value="">All</option><option value="unit1">Unit 1</option><option value="unit2">Unit 2</option>
          </select>
        </label>
        <label>Product<input placeholder="wafers" onChange={(e) => set({ product: e.target.value })} /></label>
        <label>Status
          <select onChange={(e) => set({ status: e.target.value })}>
            <option value="">All</option>
            {STATUSES.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label>Min score<input type="number" min={0} max={100} onChange={(e) => set({ min_score: e.target.value ? Number(e.target.value) : undefined })} /></label>
        <label className="ld-check"><input type="checkbox" onChange={(e) => set({ verified_only: e.target.checked })} /> Verified / likely contact</label>
        <label className="ld-check"><input type="checkbox" onChange={(e) => set({ follow_up_due: e.target.checked })} /> Follow-up due</label>
        <label>Sort
          <select value={f.sort} onChange={(e) => set({ sort: e.target.value })}>
            <option value="score">Best score</option><option value="newest">Newest</option><option value="follow_up">Follow-up date</option>
          </select>
        </label>
      </div>
      <ErrorBox error={error} />
      {data && data.total === 0 && <Empty>No leads here yet. Add or run a search task to start finding buyers.</Empty>}
      {data && data.total > 0 && (
        <>
          <div className="ld-table-wrap">
            <table className="ld-table">
              <thead>
                <tr><th>Score</th><th>Company</th><th>Country</th><th>Type</th><th>Products</th><th>Contact</th><th>Status</th></tr>
              </thead>
              <tbody>
                {data.items.map((c) => {
                  const live = c.contacts.filter((x) => !x.dead_reason);
                  const email = live.find((x) => x.email);
                  const phone = live.find((x) => x.phone_e164);
                  return (
                    <tr key={c.id} onClick={() => onOpen(c.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onOpen(c.id)}>
                      <td><ScoreChip score={c.score} /></td>
                      <td>
                        <strong>{c.name}</strong>
                        <div className="ld-muted">{c.domain || c.city || ""}{c.possible_duplicate_of ? " · possible duplicate" : ""}</div>
                      </td>
                      <td>{c.country || "—"}</td>
                      <td>{c.buyer_type || "—"}</td>
                      <td>{c.products.slice(0, 3).join(", ") || "—"}{c.units.length ? <div className="ld-muted">{c.units.join(", ")}</div> : null}</td>
                      <td>
                        {email && <div>{email.email} <BadgePill badge={email.email_badge} /></div>}
                        {phone && <div>{phone.phone_e164} <BadgePill badge={phone.phone_badge} />{phone.whatsapp ? " · WhatsApp" : ""}</div>}
                        {!email && !phone && <span className="ld-muted">No contact yet</span>}
                      </td>
                      <td>{c.status}{c.nurture_until ? <div className="ld-muted">Nurture until {c.nurture_until}</div> : null}</td>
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
