import { useEffect, useState } from "react";
import { api, safeHref } from "./api";
import { LINKEDIN_ROLES, linkedInCompanyUrl, linkedInPeopleUrl } from "./linkedin";
import { PORTAL_DONE, PortalTag } from "./portal";
import type { CompanyDetail, Contact } from "./types";
import { STATUSES } from "./types";
import { BadgePill, CATEGORY_LABEL, DepartmentTag, ErrorBox, ReasonChip, ScoreChip, bestFirst, errMsg, fmtDate, toLocalInput, STATUS_LABEL } from "./ui";

function waLink(c: Contact, company: string) {
  const digits = (c.phone_e164 || "").replace(/\D/g, "");
  const text = `Hello${c.name ? " " + c.name : ""}, this is KJS India (Hyderabad). We manufacture biscuits, wafers, chocolate and beverage products, including private label. Are you sourcing for ${company}?`;
  return `https://wa.me/${digits}?text=${encodeURIComponent(text)}`;
}

export function LeadDetail({ id, onClose, onChanged }: { id: number; onClose: () => void; onChanged: () => void }) {
  const [lead, setLead] = useState<CompanyDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [sending, setSending] = useState(false);
  const [portalMsg, setPortalMsg] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    setLead(null);
    setError(null);
    setPortalMsg(null);
    api.lead(id).then((l) => current && setLead(l)).catch((e) => current && setError(errMsg(e)));
    return () => { current = false; };
  }, [id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  /** Runs an action; returns true if it worked (the error is shown otherwise). */
  async function act(fn: () => Promise<CompanyDetail | unknown>, close = false): Promise<boolean> {
    try {
      setError(null);
      const r = await fn();
      if (close) {
        onChanged();
        onClose();
        return true;
      }
      if (r && typeof r === "object" && "id" in r) setLead(r as CompanyDetail);
      onChanged();
      return true;
    } catch (e) {
      setError(errMsg(e));
      return false;
    }
  }

  return (
    <div className="ld-drawer-backdrop" onClick={onClose}>
      <aside className="ld-drawer" role="dialog" aria-modal="true" aria-label="Lead details" onClick={(e) => e.stopPropagation()}>
        <button className="ld-close" onClick={onClose} aria-label="Close">×</button>
        <ErrorBox error={error} />
        {!lead && !error && <p className="ld-muted">Loading…</p>}
        {lead && (
          <>
            <header className="ld-detail-head">
              <ScoreChip score={lead.score} />
              <div>
                <h2>{lead.name}</h2>
                <p className="ld-muted">
                  {CATEGORY_LABEL[lead.category]} · {lead.buyer_type || "type unknown"} · {[lead.city, lead.country].filter(Boolean).join(", ") || "location unknown"}
                </p>
              </div>
            </header>

            <section className="ld-portal-box" aria-label="KJS portal">
              <div>
                <span className="ld-label">KJS portal</span>
                {lead.portal ? <PortalTag state={lead.portal} /> : <span className="ld-muted">Not sent yet</span>}
                {lead.portal?.reason && !PORTAL_DONE.includes(lead.portal.status) && <div className="ld-muted">{lead.portal.reason}</div>}
                {portalMsg && <div className="ld-muted" role="status">{portalMsg}</div>}
              </div>
              {!PORTAL_DONE.includes(lead.portal?.status ?? "not_sent") && (
                <button className="ld-primary" disabled={sending || lead.in_review} title={lead.in_review ? "Approve it in the Review queue first" : undefined}
                  onClick={async () => {
                    setSending(true);
                    try {
                      const r = await api.sendToPortal([lead.id]);
                      setPortalMsg(r.on ? null : "The portal link is not set up yet: this lead goes once it is.");
                      const mine = r.results[String(lead.id)];
                      if (mine?.status === "not_sent") setPortalMsg(`Can't be sent: ${mine.reason}`);
                      setLead({ ...(await api.lead(lead.id)) });
                      onChanged();
                    } catch (e) {
                      setError(errMsg(e));
                    } finally {
                      setSending(false);
                    }
                  }}>
                  {sending ? "Sending…" : lead.portal?.status === "failed" ? "Send again" : "Send to portal"}
                </button>
              )}
            </section>

            {lead.in_review && (
              <div className="ld-callout">
                In review{lead.possible_duplicate_of ? ` — possible duplicate of lead #${lead.possible_duplicate_of}` : " — score below the task's threshold"}.
                <div className="ld-row">
                  <button className="ld-primary" onClick={() => act(() => api.review(lead.id, true).then(() => api.lead(lead.id)))}>Approve</button>
                  {lead.possible_duplicate_of && (
                    <button onClick={() => act(() => api.merge(lead.id, lead.possible_duplicate_of!), true)}>Merge into #{lead.possible_duplicate_of}</button>
                  )}
                  <button onClick={() => act(() => api.review(lead.id, false), true)}>Reject</button>
                </div>
              </div>
            )}

            <div className="ld-grid2">
              <label>Status
                <select value={lead.status} onChange={(e) => act(() => api.updateLead(lead.id, { status: e.target.value as CompanyDetail["status"] }))}>
                  {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
                </select>
              </label>
              <label>Follow-up
                <input type="datetime-local" key={lead.follow_up_at || "none"} defaultValue={toLocalInput(lead.follow_up_at)}
                  onBlur={(e) => e.target.value !== toLocalInput(lead.follow_up_at) &&
                    act(() => api.updateLead(lead.id, { follow_up_at: e.target.value ? new Date(e.target.value).toISOString() : null }))} />
              </label>
              <label>Assigned to
                <input defaultValue={lead.assigned_to || ""} placeholder="salesperson"
                  onBlur={(e) => e.target.value !== (lead.assigned_to || "") && act(() => api.updateLead(lead.id, { assigned_to: e.target.value || null }))} />
              </label>
              <div>
                <span className="ld-label">Website</span>
                {safeHref(lead.website) ? <a href={safeHref(lead.website)} target="_blank" rel="noopener noreferrer">{lead.domain || lead.website}</a> : "—"}
              </div>
            </div>

            <h3>Contacts</h3>
            {lead.contacts.length === 0 && <p className="ld-muted">No email or phone found yet. The agent will search again in 30 days.</p>}
            <ul className="ld-contacts">
              {bestFirst(lead.contacts).map((c) => (
                <li key={c.id} className={`ld-contact${c.dead_reason ? " ld-dead" : ""}`}>
                  {(c.name || c.role || c.department) && (
                    <div className="ld-contact-who"><strong>{c.name}</strong>{c.role ? <span className="ld-muted"> · {c.role}</span> : null} <DepartmentTag department={c.department} /></div>
                  )}
                  {!c.email && !c.phone_e164 && <div className="ld-muted">No email or phone of their own: ask for them by name.</div>}
                  {c.email && (
                    <div className="ld-contact-line">
                      <span className="ld-icon" aria-hidden="true">✉</span>
                      <a href={`mailto:${c.email}`}>{c.email}</a> <BadgePill badge={c.email_badge} />
                      {!c.dead_reason && c.email_badge !== "dead" && (
                        <button className="ld-mini" onClick={() => act(() => api.addActivity(lead.id, { type: "bounce", contact_id: c.id }))}>Email bounced</button>
                      )}
                    </div>
                  )}
                  {c.phone_e164 && (
                    <div className="ld-contact-line">
                      <span className="ld-icon" aria-hidden="true">☎</span>
                      <a href={`tel:${c.phone_e164}`}>{c.phone_e164}</a> {c.phone_type && <span className="ld-muted">{c.phone_type}</span>} <BadgePill badge={c.phone_badge} />
                      {c.whatsapp && c.phone_badge !== "dead" && (
                        <a className="ld-wa" href={waLink(c, lead.name)} target="_blank" rel="noopener noreferrer">WhatsApp</a>
                      )}
                      {!c.dead_reason && c.phone_badge !== "dead" && (
                        <button className="ld-mini" onClick={() => act(() => api.addActivity(lead.id, { type: "wrong_number", contact_id: c.id }))}>Wrong number</button>
                      )}
                    </div>
                  )}
                  {c.dead_reason && <div className="ld-muted">Marked dead: {c.dead_reason}</div>}
                </li>
              ))}
            </ul>
            <div className="ld-row ld-links">
              {safeHref(lead.contact_form_url) && <a href={safeHref(lead.contact_form_url)} target="_blank" rel="noopener noreferrer">Contact form</a>}
              {Object.entries(lead.social_links).map(([k, v]) => safeHref(v) && (
                <a key={k} href={safeHref(v)} target="_blank" rel="noopener noreferrer">{k}</a>
              ))}
            </div>

            <section className="ld-linkedin" aria-label="Find on LinkedIn">
              <h3>Find on LinkedIn</h3>
              <p className="ld-muted">Opens LinkedIn in your own browser, signed in as you. The agent never reads LinkedIn.</p>
              <div className="ld-row">
                {LINKEDIN_ROLES.map((r) => (
                  <a key={r.label} className="ld-chip-link" href={linkedInPeopleUrl(lead.name, r)} target="_blank" rel="noopener noreferrer">{r.label}</a>
                ))}
                <a className="ld-chip-link" href={safeHref(lead.social_links.linkedin) || linkedInCompanyUrl(lead.name, lead.country)} target="_blank" rel="noopener noreferrer">
                  Company page
                </a>
              </div>
            </section>

            <h3>Why this score</h3>
            <ul className="ld-reasons">{lead.score_reasons.map((r) => <ReasonChip key={r} reason={r} />)}</ul>
            <p className="ld-muted">Products: {lead.products.join(", ") || "—"} · Units: {lead.units.join(", ") || "—"}{lead.nurture_until ? ` · Nurture until ${lead.nurture_until}` : ""}</p>
            {lead.description && <p>{lead.description}</p>}

            <h3>Found on</h3>
            <ul className="ld-evidence">
              {lead.evidence.map((e) => (
                <li key={e.id}>
                  <span className="ld-muted">{fmtDate(e.found_at)} · {e.source} · {e.kind.replace("_", " ")}</span>
                  {e.requirement && <div><strong>Requirement:</strong> {e.requirement}</div>}
                  {safeHref(e.url) && <div><a href={safeHref(e.url)} target="_blank" rel="noopener noreferrer">{e.url}</a></div>}
                </li>
              ))}
            </ul>

            <h3>Feedback</h3>
            <div className="ld-row">
              <button className={lead.feedback === "good" ? "ld-primary" : ""} onClick={() => act(() => api.addActivity(lead.id, { type: "feedback", feedback: "good" }))}>👍 Good lead</button>
              <button className={lead.feedback === "bad" ? "ld-danger" : ""} onClick={() => act(() => api.addActivity(lead.id, { type: "feedback", feedback: "bad" }))}>👎 Bad lead</button>
            </div>

            <h3>Notes & activity</h3>
            <form className="ld-row" onSubmit={(e) => { e.preventDefault(); if (note.trim()) act(() => api.addActivity(lead.id, { type: "note", body: note.trim() })).then((ok) => ok && setNote("")); }}>
              <input className="ld-grow" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note (call outcome, sample sent…)" />
              <button type="submit">Add</button>
            </form>
            <ul className="ld-activity">
              {lead.activities.map((a) => (
                <li key={a.id}><span className="ld-muted">{fmtDate(a.created_at)} · {a.user_id} · {a.type}</span> {a.body}</li>
              ))}
            </ul>

            <div className="ld-row ld-footer">
              {!confirmDelete ? (
                <button className="ld-danger" onClick={() => setConfirmDelete(true)}>Delete…</button>
              ) : (
                <>
                  <button className="ld-danger" onClick={() => act(() => api.deleteLead(lead.id, false), true)}>Delete (not a fit)</button>
                  <button className="ld-danger" onClick={() => act(() => api.deleteLead(lead.id, true), true)}>Opted out — never contact</button>
                  <button onClick={() => setConfirmDelete(false)}>Cancel</button>
                </>
              )}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}
