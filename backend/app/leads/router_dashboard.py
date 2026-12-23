"""Dashboard API for the sales team: /api/leads/*"""
import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload

from . import fair_contacts, portal, scoring, service
from .normalize import fold
from .auth import StaffUser, require_manager, require_staff
from .db import get_db
from .models import Activity, AgentStatus, BlockEntry, Company, Contact, Evidence, SearchTask, TaskRun
from .schemas import (ActivityIn, AlertPage, BlockIn, BlockOut, CompanyDetail, CompanyPage, FairContactsIn, LeadPatch,
                      PortalSendIn, RunOut, TaskIn, TaskOut)

router = APIRouter(prefix="/api/leads", tags=["leads"])


def _visible(q, user: StaffUser):
    # Sales see their own leads plus the unassigned pool; managers see all.
    if user.role != "manager":
        q = q.where(or_(Company.assigned_to == user.id, Company.assigned_to.is_(None)))
    return q


def _filtered(user: StaffUser, category, status, country, unit, product, buyer_type, min_score, verified_only,
              in_review, assigned_to, task_id, q, follow_up_due, found_from=None, found_to=None,
              has_purchasing=False, has_management=False):
    s = _visible(select(Company), user)
    if category:
        s = s.where(Company.category == category)
    if status:
        s = s.where(Company.status == status)
    if country:
        s = s.where(Company.country == country.upper())
    if buyer_type:
        s = s.where(Company.buyer_type == buyer_type)
    if min_score is not None:
        s = s.where(Company.score >= min_score)
    s = s.where(Company.in_review.is_(bool(in_review)))
    if assigned_to:
        s = s.where(Company.assigned_to == assigned_to)
    if unit:  # JSON list stored as text; works on PostgreSQL and SQLite
        s = s.where(cast(Company.units, String).like(f'%"{unit}"%'))
    if product:
        s = s.where(func.lower(cast(Company.products, String)).like(f"%{product.lower()}%"))
    if verified_only:
        s = s.where(Company.id.in_(select(Contact.company_id).where(or_(
            Contact.email_badge.in_(["verified", "likely"]), Contact.phone_badge.in_(["verified", "likely"])))))
    live = Contact.dead_reason.is_(None)
    if has_purchasing:  # a purchasing email or phone sales can use (not a dead or guessed one)
        s = s.where(Company.id.in_(select(Contact.company_id).where(live, Contact.department == "purchasing", or_(
            Contact.email_badge.in_(["verified", "likely", "unconfirmed"]),
            Contact.phone_badge.in_(["verified", "likely", "unconfirmed"])))))
    if has_management:  # the name of an MD, CEO, GM or owner, with or without their own email / phone
        s = s.where(Company.id.in_(select(Contact.company_id).where(live, Contact.department == "management",
                                                                    Contact.name.is_not(None))))
    if task_id:
        s = s.where(Company.id.in_(select(Evidence.company_id).where(Evidence.task_id == task_id)))
    if follow_up_due:
        s = s.where(Company.follow_up_at <= datetime.now(timezone.utc))
    # When the lead first came in. found_to is exclusive. Times are compared in UTC.
    utc = lambda d: d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    if found_from:
        s = s.where(Company.created_at >= utc(found_from))
    if found_to:
        s = s.where(Company.created_at < utc(found_to))
    if q:
        like = f"%{q.lower()}%"
        s = s.where(or_(func.lower(Company.name).like(like), func.lower(Company.domain).like(like), func.lower(Company.city).like(like),
                        Company.search_text.like(f"%{fold(q)}%"),  # "istanbul" finds "İstanbul" on any database
                        Company.id.in_(select(Contact.company_id).where(or_(func.lower(Contact.email).like(like), Contact.phone_e164.like(like)))),
                        Company.id.in_(select(Evidence.company_id).where(func.lower(Evidence.requirement).like(like)))))
    return s


def _filters(
    category: Literal["active_demand", "prospect", "needs_contact"] | None = None,
    status: str | None = None, country: str | None = Query(None, max_length=2), unit: Literal["unit1", "unit2"] | None = None,
    product: str | None = Query(None, max_length=100), buyer_type: str | None = None, min_score: int | None = Query(None, ge=0, le=100),
    verified_only: bool = False, in_review: bool = False, assigned_to: str | None = None, task_id: int | None = None,
    q: str | None = Query(None, max_length=200), follow_up_due: bool = False,
    found_from: datetime | None = None, found_to: datetime | None = None,
    has_purchasing: bool = False, has_management: bool = False,
):
    return dict(category=category, status=status, country=country, unit=unit, product=product, buyer_type=buyer_type,
                min_score=min_score, verified_only=verified_only, in_review=in_review, assigned_to=assigned_to,
                task_id=task_id, q=q, follow_up_due=follow_up_due, found_from=found_from, found_to=found_to,
                has_purchasing=has_purchasing, has_management=has_management)


def _get(db: Session, user: StaffUser, company_id: int) -> Company:
    c = db.scalar(_visible(select(Company).where(Company.id == company_id), user)
                  .options(selectinload(Company.contacts), selectinload(Company.evidence)))
    if not c:
        raise HTTPException(404, "Lead not found")
    return c


@router.get("", response_model=CompanyPage)
def list_leads(f: dict = Depends(_filters), sort: Literal["score", "newest", "follow_up"] = "score",
               offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
               db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    s = _filtered(user, **f)
    total = db.scalar(select(func.count()).select_from(s.subquery()))
    order = {"score": (Company.score.desc(), Company.updated_at.desc()), "newest": (Company.created_at.desc(),),
             "follow_up": (Company.follow_up_at.asc(),)}[sort]
    items = db.scalars(s.options(selectinload(Company.contacts)).order_by(*order, Company.id).offset(offset).limit(limit)).all()
    return {"total": total, "items": items}


def _utc(d: datetime) -> datetime:
    """PostgreSQL gives times in the connection's time zone and SQLite gives them without one (already UTC)."""
    return d.astimezone(timezone.utc) if d.tzinfo else d


ALERT_LAG = timedelta(minutes=2)


@router.get("/alerts", response_model=AlertPage)
def alerts(since: datetime | None = None, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    """Hot leads that became worth a pop-up after `since` (server time), oldest first. Without `since`: none, only
    the point to start from. Ask again with since = the last item's alert_at while `more` is true, else with
    since = `now`.

    `now` is ALERT_LAG behind the clock: alert_at is the time a lead was processed, but the row is only visible once
    its whole batch is saved, which can be later. Reading a little back means such a lead is still found next time;
    the page skips alerts it has already shown (lead id + alert_at), so the overlap is harmless."""
    clock = datetime.now(timezone.utc)
    if since is None:  # the page just opened: nothing from before this moment pops up
        return {"now": clock, "items": [], "more": False}
    since = since.astimezone(timezone.utc) if since.tzinfo else since.replace(tzinfo=timezone.utc)
    now = max(clock - ALERT_LAG, since)  # never back past where the page started (or already read)
    limit = 200
    items = db.scalars(_visible(select(Company), user).where(Company.alert_at > since, Company.alert_at <= clock,
                                                             Company.in_review.is_(False))
                       .options(selectinload(Company.contacts)).order_by(Company.alert_at, Company.id).limit(limit + 1)).all()
    return {"now": now, "items": items[:limit], "more": len(items) > limit}


@router.get("/export.csv")
def export_csv(f: dict = Depends(_filters), db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    def cell(v) -> str:
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # stop spreadsheet formula injection

    rows = db.scalars(_filtered(user, **f).options(selectinload(Company.contacts), selectinload(Company.evidence))
                      .order_by(Company.score.desc()).limit(20000)).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Company", "Category", "Score", "Status", "Buyer type", "Country", "City", "Website", "Products", "Units",
                "Contact names", "Departments", "Emails", "Phones", "WhatsApp", "Requirement", "Found on", "Assigned to", "Date found (UTC)"])
    for c in rows:
        live = [x for x in c.contacts if x.dead_reason is None]
        w.writerow([cell(v) for v in [
            c.name, c.category, c.score, c.status, c.buyer_type, c.country, c.city, c.website, ", ".join(c.products), ", ".join(c.units),
            "; ".join(f"{x.name} ({x.role})" if x.role else x.name for x in live if x.name),
            "; ".join(f"{x.email or x.phone_e164} [{x.department}]" for x in live if x.department and (x.email or x.phone_e164)),
            "; ".join(f"{x.email} [{x.email_badge}]" for x in live if x.email),
            "; ".join(f"{x.phone_e164} [{x.phone_badge}]" for x in live if x.phone_e164),
            "; ".join(x.phone_e164 for x in live if x.whatsapp and x.phone_e164),
            " | ".join(e.requirement for e in c.evidence if e.requirement)[:1000],
            " ".join(e.url for e in c.evidence if e.url)[:1000], c.assigned_to,
            _utc(c.created_at).strftime("%Y-%m-%d %H:%M") if c.created_at else ""]])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="leads.csv"'})


@router.get("/{company_id:int}", response_model=CompanyDetail)
def get_lead(company_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    c = _get(db, user, company_id)
    c.activities = db.scalars(select(Activity).where(Activity.company_id == c.id)
                              .order_by(Activity.created_at.desc(), Activity.id.desc()).limit(200)).all()
    c.portal = portal.state_of(db, [c.id]).get(c.id)
    return c


# ---------- Fair contacts (badge scans, business cards; fair_contacts.py) ----------
@router.post("/fair-contacts")
def import_fair_contacts(body: FairContactsIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    """People met at a fair who agreed to be contacted. Rows without consent are refused, never stored."""
    try:
        return fair_contacts.import_rows(db, fair=body.fair, method=body.method, text=body.csv, user_id=user.id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


# ---------- Send to portal (kjs-global-site buyer records; portal.py) ----------
@router.post("/portal/send")
def send_to_portal(body: PortalSendIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    """Queue the leads for the portal and try to deliver them now. A lead the portal can't take yet stays waiting
    and is tried again in the background. Answer: {"on", "results": {id: {"status", "reason"}}}."""
    ids = list(dict.fromkeys(body.company_ids))
    companies = db.scalars(_visible(select(Company).where(Company.id.in_(ids)), user)
                           .options(selectinload(Company.contacts))).all()
    found = {c.id for c in companies}
    results = {i: {"status": "not_sent", "reason": "lead not found"} for i in ids if i not in found}
    results |= portal.queue(db, list(companies), user.id)
    if portal.settings.portal_on:
        portal.deliver_due(db)
        for i, st in portal.state_of(db, list(found)).items():
            results[i] = {"status": st["status"], "reason": st["reason"]}
    return {"on": portal.settings.portal_on, "results": results}


@router.get("/portal/state")
def portal_state(ids: str = Query(..., max_length=2000), db: Session = Depends(get_db),
                 user: StaffUser = Depends(require_staff)):
    """{id: {"status", "reason", "sent_at"}} for the listed lead ids (comma-separated) that were ever sent."""
    try:
        wanted = [int(x) for x in ids.split(",") if x.strip()][:200]
    except ValueError:
        raise HTTPException(422, "ids must be numbers separated by commas") from None
    visible = set(db.scalars(_visible(select(Company.id).where(Company.id.in_(wanted)), user)).all())
    return {"on": portal.settings.portal_on, "items": portal.state_of(db, sorted(visible))}


@router.patch("/{company_id:int}", response_model=CompanyDetail)
def update_lead(company_id: int, body: LeadPatch, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    c = _get(db, user, company_id)
    data = body.model_dump(exclude_unset=True)
    if "assigned_to" in data and user.role != "manager" and data["assigned_to"] not in (None, user.id):
        raise HTTPException(403, "Only managers can assign leads to others")
    if data.get("status") and data["status"] != c.status:
        db.add(Activity(company_id=c.id, user_id=user.id, type="status", body=f"{c.status} → {data['status']}"))
    released = data.get("in_review") is False and c.in_review
    for k, v in data.items():
        setattr(c, k, v)
    if released and scoring.is_hot(c):  # out of Review while hot: sales hear about it now
        c.alert_at = datetime.now(timezone.utc)
    db.commit()
    return get_lead(company_id, db, user)


@router.post("/{company_id:int}/activities", response_model=CompanyDetail)
def add_activity(company_id: int, body: ActivityIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    c = _get(db, user, company_id)
    contact = None
    if body.contact_id is not None:
        contact = db.get(Contact, body.contact_id)
        if not contact or contact.company_id != c.id:
            raise HTTPException(404, "Contact not found")
    if body.type in ("wrong_number", "bounce"):
        if not contact:
            raise HTTPException(422, "contact_id is required")
        if body.type == "wrong_number":
            contact.phone_badge, contact.whatsapp = "dead", False
        else:
            contact.email_badge = "dead"
        contact.dead_reason = body.type.replace("_", " ")
    if body.type == "feedback":
        if not body.feedback:
            raise HTTPException(422, "feedback must be good or bad")
        c.feedback = body.feedback
    db.add(Activity(company_id=c.id, contact_id=contact.id if contact else None, user_id=user.id, type=body.type,
                    body=body.body if body.type != "feedback" else body.feedback))
    db.flush()
    db.refresh(c, attribute_names=["contacts", "evidence"])
    service.recompute(db, c)
    db.commit()
    return get_lead(company_id, db, user)


@router.post("/{company_id:int}/review")
def review_decision(company_id: int, approve: bool, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    """Approve moves the lead to the sales lists; reject deletes it and stops it being collected again."""
    c = _get(db, user, company_id)
    if approve:
        c.in_review = False
        c.possible_duplicate_of = None
        if scoring.is_hot(c):  # held back in Review until now: sales hear about it at approval
            c.alert_at = datetime.now(timezone.utc)
    else:
        service.delete_company(db, c, reason="rejected")
    db.commit()
    return {"approved": approve}


@router.post("/{company_id:int}/merge-into/{target_id:int}", response_model=CompanyDetail)
def merge(company_id: int, target_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    if company_id == target_id:
        raise HTTPException(422, "Cannot merge a lead into itself")
    src, dst = _get(db, user, company_id), _get(db, user, target_id)
    for attr in ("website", "country", "city", "address", "buyer_type", "description", "contact_form_url", "assigned_to"):
        if not getattr(dst, attr) and getattr(src, attr):
            setattr(dst, attr, getattr(src, attr))
    dst.products = sorted({*dst.products, *src.products})
    dst.units = sorted({*dst.units, *src.units})
    dst.social_links = {**src.social_links, **dst.social_links}
    have = {(x.email, x.phone_e164) for x in dst.contacts}
    for x in list(src.contacts):  # move between collections so delete-orphan doesn't remove them
        if (x.email, x.phone_e164) not in have:
            src.contacts.remove(x)
            dst.contacts.append(x)
    for e in list(src.evidence):
        src.evidence.remove(e)
        dst.evidence.append(e)
    db.execute(Activity.__table__.update().where(Activity.company_id == src.id).values(company_id=dst.id))
    db.flush()
    src_domain = src.domain
    db.delete(src)
    db.flush()
    if src_domain and not dst.domain:
        dst.domain = src_domain
    db.refresh(dst, attribute_names=["contacts", "evidence"])
    service.recompute(db, dst)
    db.add(Activity(company_id=dst.id, user_id=user.id, type="note", body=f"Merged duplicate lead #{company_id}"))
    db.commit()
    return get_lead(target_id, db, user)


@router.delete("/{company_id:int}", status_code=204)
def delete_lead(company_id: int, opt_out: bool = False, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    service.delete_company(db, _get(db, user, company_id), reason="opt_out" if opt_out else "deleted")
    db.commit()


# ---------- Search tasks ----------
@router.get("/tasks", response_model=list[TaskOut])
def list_tasks(db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    return db.scalars(select(SearchTask).order_by(SearchTask.id)).all()


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(body: TaskIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    data = body.model_dump()
    data["directory_urls"] = [str(u) for u in body.directory_urls]
    data["feed_urls"] = [str(u) for u in body.feed_urls]
    t = SearchTask(**data, created_by=user.id, next_run_at=datetime.now(timezone.utc))
    db.add(t)
    db.commit()
    return t


def _task(db: Session, task_id: int) -> SearchTask:
    t = db.get(SearchTask, task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@router.put("/tasks/{task_id:int}", response_model=TaskOut)
def update_task(task_id: int, body: TaskIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    t = _task(db, task_id)
    data = body.model_dump()
    data["directory_urls"] = [str(u) for u in body.directory_urls]
    data["feed_urls"] = [str(u) for u in body.feed_urls]
    for k, v in data.items():
        setattr(t, k, v)
    db.commit()
    return t


@router.delete("/tasks/{task_id:int}", status_code=204)
def delete_task(task_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    db.delete(_task(db, task_id))  # leads found by it are kept
    db.commit()


@router.post("/tasks/{task_id:int}/run", response_model=TaskOut)
def run_task_now(task_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    t = _task(db, task_id)
    t.next_run_at = datetime.now(timezone.utc)
    t.enabled = True
    db.commit()
    return t


@router.get("/tasks/{task_id:int}/runs", response_model=list[RunOut])
def task_runs(task_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    return db.scalars(select(TaskRun).where(TaskRun.task_id == task_id).order_by(TaskRun.id.desc()).limit(100)).all()


# ---------- Block list ----------
@router.get("/blocklist", response_model=list[BlockOut])
def list_blocks(db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    return db.scalars(select(BlockEntry).order_by(BlockEntry.type, BlockEntry.value)).all()


@router.post("/blocklist", response_model=BlockOut, status_code=201)
def add_block(body: BlockIn, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    value = body.value.strip().lower()
    if db.scalar(select(BlockEntry).where(BlockEntry.type == body.type, BlockEntry.value == value)):
        raise HTTPException(409, "Already in the block list")
    b = BlockEntry(type=body.type, value=value, note=body.note)
    db.add(b)
    db.commit()
    return b


@router.delete("/blocklist/{block_id:int}", status_code=204)
def delete_block(block_id: int, db: Session = Depends(get_db), user: StaffUser = Depends(require_manager)):
    b = db.get(BlockEntry, block_id)
    if not b:
        raise HTTPException(404, "Not found")
    db.delete(b)
    db.commit()


# ---------- Reports & status ----------
@router.get("/reports")
def reports(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    base = select(Company).where(Company.created_at >= since)

    sub = base.subquery()

    def group(col):
        return {k or "unknown": n for k, n in db.execute(select(col, func.count()).group_by(col))}

    total = db.scalar(select(func.count()).select_from(sub)) or 0
    with_contact = db.scalar(select(func.count(func.distinct(Contact.company_id))).where(
        Contact.company_id.in_(select(sub.c.id)),
        or_(Contact.email_badge.in_(["verified", "likely"]), Contact.phone_badge.in_(["verified", "likely"])))) or 0
    by_source = dict(db.execute(select(Evidence.source, func.count(func.distinct(Evidence.company_id)))
                                .where(Evidence.found_at >= since).group_by(Evidence.source)).all())
    good = db.scalar(select(func.count()).select_from(sub).where(sub.c.feedback == "good")) or 0
    bad = db.scalar(select(func.count()).select_from(sub).where(sub.c.feedback == "bad")) or 0
    return {
        "days": days, "total": total, "verified_contact_rate": round(with_contact / total, 3) if total else None,
        "good_rate": round(good / (good + bad), 3) if good + bad else None,
        "by_category": group(sub.c.category), "by_status": group(sub.c.status), "by_country": group(sub.c.country),
        "by_source": by_source,
    }


@router.get("/agent-status")
def agent_status(db: Session = Depends(get_db), user: StaffUser = Depends(require_staff)):
    s = db.get(AgentStatus, 1)
    last = s.last_heartbeat if s else None
    if last and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    online = bool(last and datetime.now(timezone.utc) - last < timedelta(minutes=15))
    errors = db.scalars(select(TaskRun).where(TaskRun.status == "failed").order_by(TaskRun.id.desc()).limit(10)).all()
    return {"online": online, "last_heartbeat": last, "version": s.version if s else None, "info": s.info if s else {},
            "recent_errors": [RunOut.model_validate(e) for e in errors]}
