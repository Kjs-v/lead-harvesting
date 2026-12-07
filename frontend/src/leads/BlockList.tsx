import { useEffect, useState } from "react";
import { api } from "./api";
import type { BlockEntry } from "./types";
import { Empty, ErrorBox, errMsg } from "./ui";

const TYPES: { id: BlockEntry["type"]; label: string; hint: string }[] = [
  { id: "customer", label: "Existing customer", hint: "Company name or website, e.g. Nestle" },
  { id: "competitor", label: "Competitor", hint: "Company name or website" },
  { id: "manufacturer", label: "Manufacturer (not a buyer)", hint: "Company name or website" },
  { id: "domain", label: "Website domain", hint: "e.g. example.com" },
  { id: "keyword", label: "Keyword", hint: "Any lead mentioning it is skipped" },
];

export function BlockList() {
  const [items, setItems] = useState<BlockEntry[] | null>(null);
  const [type, setType] = useState<BlockEntry["type"]>("customer");
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = () => api.blocklist().then(setItems).catch((e) => setError(errMsg(e)));
  useEffect(() => { load(); }, []);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    try {
      setError(null);
      await api.addBlock({ type, value: value.trim(), note: null });
      setValue("");
      load();
    } catch (err) {
      setError(errMsg(err));
    }
  }

  return (
    <section>
      <div className="ld-head"><div><h2>Block list</h2><p className="ld-muted">The agent never brings these back as leads.</p></div></div>
      <ErrorBox error={error} />
      <form className="ld-row ld-card" onSubmit={add}>
        <select value={type} onChange={(e) => setType(e.target.value as BlockEntry["type"])}>{TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}</select>
        <input className="ld-grow" required value={value} onChange={(e) => setValue(e.target.value)} placeholder={TYPES.find((t) => t.id === type)!.hint} />
        <button className="ld-primary" type="submit">Add</button>
      </form>
      {items && !items.length && <Empty>Nothing blocked yet. Add your existing customers and competitors.</Empty>}
      {items && items.length > 0 && (
        <table className="ld-table ld-small">
          <thead><tr><th>Type</th><th>Value</th><th></th></tr></thead>
          <tbody>{items.map((b) => (
            <tr key={b.id}><td>{TYPES.find((t) => t.id === b.type)?.label}</td><td>{b.value}</td>
              <td><button className="ld-link" onClick={() => api.deleteBlock(b.id).then(load).catch((e) => setError(errMsg(e)))}>Remove</button></td></tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}
