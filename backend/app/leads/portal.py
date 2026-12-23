"""Send to portal: leads sales pick go to kjs-global-site as buyer records (portal backlog R146).

Sales press "Send to portal" on a lead (or on ticked rows). Each lead gets one row in leads_portal_sends (the outbox):
- waiting:   queued, or the portal could not be reached yet; tried again later (deliver_due), so no lead is lost
             while the portal is down
- sent:      the portal saved it as a buyer record (record_id)
- duplicate: the portal already had this buyer ("already in the portal"): nothing to do
- refused:   the portal said no, with its reason (for example an unknown category)
- failed:    still not delivered after PORTAL_MAX_TRIES tries; sales can press Send again

Calls are signed like the agent's calls to this website (auth.sign: HMAC-SHA256 of timestamp, method, path and the
body's hash) with LEADS_PORTAL_SECRET, the same value as LEAD_AGENT_SECRET on the portal. The portal only accepts
them over the private Docker network (its Nginx refuses /api/v1/integrations/ from outside).

What we send: the best email (verified, likely or unconfirmed; never guessed or dead) and the best phone (WhatsApp
first, never dead), from the purchasing contact first, then management. Everything else goes into the notes.
"""
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import scoring
from .auth import sign
from .config import settings
from .models import Company, PortalSend, SearchTask

PATH = "/api/v1/integrations/lead-agent/records"
DONE = {"sent", "duplicate"}  # nothing more to do; sending again changes nothing
DEPARTMENT_ORDER = {"purchasing": 0, "management": 1, "sales": 2, "general": 3}
EMAIL_ORDER = {"verified": 0, "likely": 1, "unconfirmed": 2}
PHONE_ORDER = {"verified": 0, "likely": 1, "unconfirmed": 2}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def country_name(code: str | None) -> str:
    """NG -> Nigeria (the portal stores names). Unknown codes stay as they are."""
    if not code:
        return ""
    try:
        from phonenumbers.geocoder import _region_display_name
        return _region_display_name(code.upper(), "en") or code.upper()
    except Exception:  # a newer phonenumbers without this helper: the code is still useful to sales
        return code.upper()


def why_not(c: Company) -> str | None:
    """Why this lead can't be sent (None = it can)."""
    if c.in_review:
        return "approve it in the Review queue first"
    if c.status == "opted_out":
        return "the buyer opted out"
    if not any((x.email and x.email_badge in scoring.USABLE) or (x.phone_e164 and x.phone_badge in scoring.USABLE)
               for x in c.contacts):
        return "no usable email or phone"
    return None


def _contacts_in_order(c: Company):
    return sorted(c.contacts, key=lambda x: (DEPARTMENT_ORDER.get(x.department or "general", 3), x.id))


def payload(c: Company, task_names: dict[int, str]) -> dict:
    """One lead as the portal's endpoint takes it."""
    people = _contacts_in_order(c)
    emails = [x for x in people if x.email and x.email_badge in EMAIL_ORDER]
    phones = [x for x in people if x.phone_e164 and x.phone_badge in PHONE_ORDER]
    email = min(emails, key=lambda x: EMAIL_ORDER[x.email_badge], default=None)
    phone = min(phones, key=lambda x: (not x.whatsapp, PHONE_ORDER[x.phone_badge]), default=None)
    named = next((x for x in people if x.name), None)
    fairs = sorted({f for e in c.evidence if (f := scoring.fair_of(e.url))})
    lines = [" · ".join(p for p in (f"Score {c.score}", c.buyer_type or "", ", ".join(c.products or [])) if p)]
    if fairs:
        lines.append("Trade fair exhibitor: " + ", ".join(fairs))
    if email:
        lines.append(f"Email {email.email} ({email.email_badge})")
    if phone:
        lines.append(f"Phone {phone.phone_e164} ({phone.phone_badge}{', WhatsApp' if phone.whatsapp else ''})")
    others = []
    for x in people:
        bits = [b for b in (x.name, x.role, x.email if x.email_badge in EMAIL_ORDER else None,
                            x.phone_e164 if x.phone_badge in PHONE_ORDER else None) if b]
        if bits and x not in (email, phone):
            others.append(" / ".join(bits))
    if others:
        lines.append("Other contacts: " + "; ".join(others[:8]))
    if c.score_reasons:
        lines.append("Why this lead: " + "; ".join(c.score_reasons[:12]))
    for e in sorted(c.evidence, key=lambda e: e.found_at or utcnow(), reverse=True)[:3]:
        where = task_names.get(e.task_id or 0, "")
        lines.append(f"Found on: {e.url or e.source}" + (f" (task: {where})" if where else ""))
    if c.city or c.address:
        lines.append("Address: " + ", ".join(p for p in (c.address, c.city) if p))
    return {
        "external_key": f"la:{c.id}",
        "company": c.name,
        "contact_name": (named.name if named else "") or "",
        "email": email.email if email else "",
        "phone": phone.phone_e164 if phone else "",
        "country": country_name(c.country),
        "website": c.website or "",
        "products": list(c.products or []),
        "notes": "\n".join(lines),
    }


def queue(db: Session, companies: list[Company], user_id: str) -> dict[int, dict]:
    """Put leads in the outbox. Returns {company_id: {"status", "reason"}} for each lead asked about."""
    out: dict[int, dict] = {}
    rows = {r.company_id: r for r in db.scalars(select(PortalSend).where(
        PortalSend.company_id.in_([c.id for c in companies]))).all()}
    for c in companies:
        row = rows.get(c.id)
        if row and row.status in DONE:
            out[c.id] = {"status": row.status, "reason": row.reason or ""}
            continue
        reason = why_not(c)
        if reason:
            out[c.id] = {"status": "not_sent", "reason": reason}
            continue
        if not row:
            row = PortalSend(company_id=c.id)
            db.add(row)
        row.status, row.reason, row.tries, row.next_try_at, row.sent_by = "waiting", "", 0, utcnow(), user_id
        out[c.id] = {"status": "waiting", "reason": ""}
    db.commit()
    return out


def _post(body: bytes) -> tuple[int, dict]:
    """POST the signed body to the portal. Returns (HTTP status, JSON answer); raises OSError when unreachable."""
    ts = int(utcnow().timestamp())
    req = urllib.request.Request(
        settings.portal_url.rstrip("/") + PATH, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Lead-Agent-Timestamp": str(ts),
                 "X-Lead-Agent-Signature": sign(settings.portal_secret, "POST", PATH, body, ts)})
    try:
        with urllib.request.urlopen(req, timeout=settings.portal_timeout_seconds) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            answer = json.loads(e.read() or b"{}")
        except ValueError:
            answer = {}
        return e.code, answer


def _wait(row: PortalSend, reason: str) -> None:
    """Not delivered this time: try again later (a longer wait after each try), or give up after the last try."""
    row.tries += 1
    row.reason = reason[:300]
    if row.tries >= settings.portal_max_tries:
        row.status = "failed"
        row.next_try_at = None
    else:
        row.next_try_at = utcnow() + timedelta(minutes=min(2 ** row.tries, 240))


def deliver_due(db: Session, post=None) -> dict:
    """Send every waiting lead whose time has come, in calls of at most portal_batch leads. Returns counts.
    `post` is for tests (a fake portal); by default the real _post."""
    post = post or _post
    counts = {"sent": 0, "duplicate": 0, "refused": 0, "waiting": 0, "failed": 0}
    if not settings.portal_url or len(settings.portal_secret) < 32:
        return {**counts, "skipped": "LEADS_PORTAL_URL / LEADS_PORTAL_SECRET not set"}
    due = db.scalars(select(PortalSend).where(PortalSend.status == "waiting", PortalSend.next_try_at <= utcnow())
                     .order_by(PortalSend.id).limit(settings.portal_batch * 10)).all()
    for i in range(0, len(due), settings.portal_batch):
        part = due[i:i + settings.portal_batch]
        companies = {c.id: c for c in db.scalars(select(Company).where(Company.id.in_([r.company_id for r in part]))
                                                  .options(selectinload(Company.contacts),
                                                           selectinload(Company.evidence))).all()}
        task_ids = {e.task_id for c in companies.values() for e in c.evidence if e.task_id}
        task_names = dict(db.execute(select(SearchTask.id, SearchTask.name).where(SearchTask.id.in_(task_ids))).all()) \
            if task_ids else {}
        sendable = []
        for row in part:
            c = companies.get(row.company_id)
            reason = why_not(c) if c else "the lead was deleted"
            if reason:  # changed since it was queued (opted out, moved to Review...)
                row.status, row.reason, row.next_try_at = "refused", reason, None
            else:
                sendable.append((row, c))
        if not sendable:
            db.commit()
            continue
        names = sorted({task_names[e.task_id] for _, c in sendable for e in c.evidence if e.task_id in task_names})
        list_name = "Lead agent: " + (names[0] if len(names) == 1 else f"sent {utcnow():%d %b %Y}")
        body = json.dumps({"list_name": list_name, "leads": [payload(c, task_names) for _, c in sendable]}).encode()
        try:
            status, answer = post(body)
        except OSError as e:  # portal down or unreachable: every lead of this call waits
            for row, _ in sendable:
                _wait(row, f"portal not reachable: {e}")
            db.commit()
            continue
        results = {r.get("external_key"): r for r in answer.get("results") or []} if status == 200 else {}
        for row, c in sendable:
            r = results.get(f"la:{c.id}")
            if not r:
                why = answer.get("message") or f"portal answered {status}"
                _wait(row, why)
            elif r["status"] == "added":
                row.status, row.reason, row.record_id, row.sent_at = "sent", "", r.get("record_id"), utcnow()
                row.next_try_at = None
            elif r["status"] == "duplicate":
                row.status, row.reason, row.sent_at, row.next_try_at = "duplicate", r.get("reason") or "", utcnow(), None
            else:
                row.status, row.reason, row.next_try_at = "refused", r.get("reason") or "refused", None
        db.commit()
    for row in due:
        counts[row.status] = counts.get(row.status, 0) + 1
    return counts


def state_of(db: Session, company_ids: list[int]) -> dict[int, dict]:
    """{company_id: {"status", "reason", "sent_at"}} for the leads that were ever queued."""
    return {r.company_id: {"status": r.status, "reason": r.reason or "", "sent_at": r.sent_at, "tries": r.tries}
            for r in db.scalars(select(PortalSend).where(PortalSend.company_id.in_(company_ids))).all()}
