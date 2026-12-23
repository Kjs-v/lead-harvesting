"""Leads tables (all prefixed `leads_`). Portable types: PostgreSQL in production, SQLite for local tests.

User references (`assigned_to`, `user_id`, `created_by`) are plain strings so the module does not
depend on the main site's users table. They can become foreign keys when merged.
"""
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SearchTask(Base):
    __tablename__ = "leads_search_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    products: Mapped[list] = mapped_column(JSON, default=list)        # ["wafers", "biscuits"]
    units: Mapped[list] = mapped_column(JSON, default=list)           # ["unit1", "unit2"]
    locations: Mapped[list] = mapped_column(JSON, default=list)       # ["Lagos, Nigeria"] (map / directory searches)
    countries: Mapped[list] = mapped_column(JSON, default=list)       # ISO-2 codes, e.g. ["NG", "GH"]
    buyer_types: Mapped[list] = mapped_column(JSON, default=list)     # importer, distributor, wholesaler, retailer, brand
    languages: Mapped[list] = mapped_column(JSON, default=list)       # ["en", "fr"]
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list] = mapped_column(JSON, default=list)
    sources: Mapped[list] = mapped_column(JSON, default=list)         # osm, wikidata, web_search, directory_pages, news_feeds, trade_fairs
    directory_urls: Mapped[list] = mapped_column(JSON, default=list)  # embassy importer lists, fair exhibitor pages...
    feed_urls: Mapped[list] = mapped_column(JSON, default=list)       # RSS / Atom: buy leads, tenders, trade news
    fairs: Mapped[list | None] = mapped_column(JSON, default=list)    # trade fairs to read: anuga, ism, sial
    schedule_minutes: Mapped[int] = mapped_column(Integer, default=1440)
    keep_rule: Mapped[str] = mapped_column(String(20), default="all")  # all | contact_only | min_score
    keep_min_score: Mapped[int] = mapped_column(Integer, default=70)
    min_score: Mapped[int] = mapped_column(Integer, default=40)        # below this -> review queue
    max_companies_per_run: Mapped[int] = mapped_column(Integer, default=30)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TaskRun(Base):
    __tablename__ = "leads_task_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("leads_search_tasks.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(50))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20))  # ok | failed
    found: Mapped[int] = mapped_column(Integer, default=0)
    new_leads: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    # notes from the source, companies dropped (reason -> count), what happened to the leads sent (added, review...)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Company(Base):
    __tablename__ = "leads_companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    normalized_name: Mapped[str] = mapped_column(String(300), index=True)
    search_text: Mapped[str | None] = mapped_column(String(700))  # normalize.fold(name + city), for the search box
    # When this lead last became worth a pop-up for sales: a new buy request or tender, a score reaching the hot
    # level, or approval from Review while hot. The Leads page polls /api/leads/alerts for newer ones.
    alert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    domain: Mapped[str | None] = mapped_column(String(253), unique=True)
    website: Mapped[str | None] = mapped_column(String(500))
    country: Mapped[str | None] = mapped_column(String(2), index=True)
    city: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(500))
    buyer_type: Mapped[str | None] = mapped_column(String(30))
    products: Mapped[list] = mapped_column(JSON, default=list)
    units: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str | None] = mapped_column(Text)
    contact_form_url: Mapped[str | None] = mapped_column(String(500))
    social_links: Mapped[dict] = mapped_column(JSON, default=dict)
    category: Mapped[str] = mapped_column(String(20), index=True)  # active_demand | prospect | needs_contact
    score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    score_reasons: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    assigned_to: Mapped[str | None] = mapped_column(String(100), index=True)
    in_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    possible_duplicate_of: Mapped[int | None] = mapped_column(ForeignKey("leads_companies.id", ondelete="SET NULL"))
    nurture_until: Mapped[date | None] = mapped_column(Date)
    feedback: Mapped[str | None] = mapped_column(String(10))  # good | bad
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    contacts: Mapped[list["Contact"]] = relationship(back_populates="company", cascade="all, delete-orphan", passive_deletes=True)
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="company", cascade="all, delete-orphan", passive_deletes=True)


class Contact(Base):
    __tablename__ = "leads_contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("leads_companies.id", ondelete="CASCADE"), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(200))
    department: Mapped[str | None] = mapped_column(String(20))  # purchasing | management | sales | general
    email: Mapped[str | None] = mapped_column(String(254), index=True)
    email_badge: Mapped[str | None] = mapped_column(String(15))  # verified | likely | unconfirmed | guessed | dead
    phone_e164: Mapped[str | None] = mapped_column(String(20), index=True)
    phone_type: Mapped[str | None] = mapped_column(String(20))
    phone_badge: Mapped[str | None] = mapped_column(String(15))
    whatsapp: Mapped[bool] = mapped_column(Boolean, default=False)
    dead_reason: Mapped[str | None] = mapped_column(String(200))
    seen_count: Mapped[int] = mapped_column(Integer, default=1)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    company: Mapped[Company] = relationship(back_populates="contacts")


class Evidence(Base):
    """Every time a company was found: where, when, and what they asked for."""
    __tablename__ = "leads_evidence"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("leads_companies.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("leads_search_tasks.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(50))
    kind: Mapped[str] = mapped_column(String(20))  # active_demand | tender | prospect
    url: Mapped[str | None] = mapped_column(String(1000))
    snippet: Mapped[str | None] = mapped_column(Text)
    requirement: Mapped[str | None] = mapped_column(Text)
    external_key: Mapped[str] = mapped_column(String(200), unique=True)
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    company: Mapped[Company] = relationship(back_populates="evidence")


class Activity(Base):
    __tablename__ = "leads_activities"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("leads_companies.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("leads_contacts.id", ondelete="SET NULL"))
    user_id: Mapped[str | None] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(20))  # note | status | call | email | whatsapp | feedback | wrong_number | bounce
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BlockEntry(Base):
    __tablename__ = "leads_blocklist"
    __table_args__ = (UniqueConstraint("type", "value"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(20))  # customer | competitor | manufacturer | domain | keyword
    value: Mapped[str] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Suppression(Base):
    """Opt-outs and deletions, stored only as SHA-256 hashes so they are never collected again."""
    __tablename__ = "leads_suppression"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    reason: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentStatus(Base):
    __tablename__ = "leads_agent_status"
    id: Mapped[int] = mapped_column(primary_key=True)
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[str | None] = mapped_column(String(50))
    info: Mapped[dict] = mapped_column(JSON, default=dict)


class PortalSend(Base):
    """The outbox to kjs-global-site (portal.py): one row per lead sales sent, and what the portal answered."""
    __tablename__ = "leads_portal_sends"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("leads_companies.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(15), default="waiting", index=True)  # waiting|sent|duplicate|refused|failed
    reason: Mapped[str | None] = mapped_column(String(300))
    record_id: Mapped[int | None] = mapped_column(Integer)  # the portal's buyer record
    tries: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
