import { useState } from "react";
import { api } from "./api";
import { ErrorBox, errMsg } from "./ui";

type Result = { added: number; merged: number; skipped: { row: number; reason: string }[]; skipped_count: number };

const METHODS = [
  { id: "badge_scan", label: "Badge scans from our stand" },
  { id: "business_card", label: "Business cards" },
  { id: "meeting", label: "Fair meetings (matchmaking)" },
] as const;

/** People KJS met at a fair who agreed to be contacted: import their CSV as leads. */
export function FairContacts({ onImported }: { onImported: () => void }) {
  const [fair, setFair] = useState("");
  const [method, setMethod] = useState<(typeof METHODS)[number]["id"]>("badge_scan");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const r = await api.fairContacts({ fair: fair.trim(), method, csv: await file.text() });
      setResult(r);
      onImported();
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ld-card ld-form">
      <h2>Fair contacts</h2>
      <p className="ld-muted">
        People you met at a fair: your stand's badge scans, business cards, matchmaking meetings. Only people who agreed to be
        contacted: rows without <strong>yes</strong> in the Consent column are refused and never stored. Each lead keeps a note
        of when and where consent was given. Fairs' own visitor lists are never used.
      </p>
      <p className="ld-muted">
        CSV columns (first row): <strong>Company</strong>, <strong>Consent</strong>, and any of Name (or First name, Last name), Job title,
        Email, Phone, Country, Website, Notes. Export it from the badge scanner app, or type the cards into a sheet and save as CSV.
      </p>
      <ErrorBox error={error} />
      <form onSubmit={send} className="ld-form">
        <label>Fair and year<input required minLength={2} maxLength={60} value={fair} onChange={(e) => setFair(e.target.value)} placeholder="Gulfood 2027" /></label>
        <label>Where the contacts come from
          <select value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
            {METHODS.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
        </label>
        <label>CSV file<input type="file" accept=".csv,text/csv" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
        <div className="ld-row"><button className="ld-primary" type="submit" disabled={busy || !file}>{busy ? "Importing…" : "Import"}</button></div>
      </form>
      {result && (
        <div role="status" className="ld-callout">
          <strong>{result.added} new {result.added === 1 ? "lead" : "leads"}, {result.merged} added to leads we already had, {result.skipped_count} skipped.</strong>
          {result.skipped.length > 0 && (
            <ul>{result.skipped.map((s) => <li key={s.row}>Row {s.row}: {s.reason}</li>)}</ul>
          )}
        </div>
      )}
    </section>
  );
}
