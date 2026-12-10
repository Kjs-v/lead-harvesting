"""Private API used only by the agent VPS: /internal/agent/*. Every request is HMAC-signed."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import service
from .auth import require_agent
from .db import get_db
from .models import AgentStatus, BlockEntry, Company, Evidence, SearchTask, TaskRun
from .normalize import normalize_domain, normalize_name
from .schemas import AgentTasksResponse, Heartbeat, IngestRequest, IngestResult, RunReport

router = APIRouter(prefix="/internal/agent", tags=["leads-agent"], dependencies=[Depends(require_agent)], include_in_schema=False)


@router.post("/claim-tasks", response_model=AgentTasksResponse)
def claim_due_tasks(db: Session = Depends(get_db)):
    """Return tasks that are due and move their next run forward, so a task is never handed out twice."""
    now = datetime.now(timezone.utc)
    due = db.scalars(select(SearchTask).where(SearchTask.enabled.is_(True), SearchTask.next_run_at <= now)
                     .order_by(SearchTask.next_run_at).limit(5)).all()
    claimed = []
    for t in due:
        # Conditional update: only one claimer wins if two agents ever run at once.
        res = db.execute(update(SearchTask).where(SearchTask.id == t.id, SearchTask.next_run_at == t.next_run_at)
                         .values(next_run_at=now + timedelta(minutes=t.schedule_minutes), last_run_at=now))
        if res.rowcount == 1:
            claimed.append(t)
    db.commit()
    blocks = db.scalars(select(BlockEntry)).all()
    domains = sorted({d for b in blocks if b.type in ("domain", "customer", "competitor", "manufacturer") and (d := normalize_domain(b.value))})
    names = sorted({n for b in blocks if b.type in ("customer", "competitor", "manufacturer") and (n := normalize_name(b.value))})
    for t in claimed:
        db.refresh(t)
    return {"tasks": claimed, "blocked_domains": domains, "blocked_names": names}


@router.post("/leads", response_model=IngestResult)
def ingest_leads(body: IngestRequest, db: Session = Depends(get_db)):
    results, review = {}, []
    for item in body.leads:
        try:
            with db.begin_nested():
                results[item.external_key] = service.ingest(db, item)
        except Exception as e:  # one bad lead must not lose the whole batch
            results[item.external_key] = f"error: {type(e).__name__}"
            continue
        if results[item.external_key] == "added" and db.scalar(
                select(Company.in_review).join(Evidence, Evidence.company_id == Company.id)
                .where(Evidence.external_key == item.external_key)):
            review.append(item.external_key)
    db.commit()
    return {"results": results, "review": review}


@router.post("/runs")
def report_run(body: RunReport, db: Session = Depends(get_db)):
    if db.get(SearchTask, body.task_id):
        db.add(TaskRun(**body.model_dump()))
        db.commit()
    return {"ok": True}


@router.post("/heartbeat")
def heartbeat(body: Heartbeat, db: Session = Depends(get_db)):
    s = db.get(AgentStatus, 1) or AgentStatus(id=1)
    s.last_heartbeat, s.version, s.info = datetime.now(timezone.utc), body.version, body.info
    db.add(s)
    db.commit()
    return {"ok": True}
