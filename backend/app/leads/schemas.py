import json
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

Str100 = Annotated[str, Field(max_length=100)]
Str300 = Annotated[str, Field(max_length=300)]
SourceName = Literal["osm", "wikidata", "web_search", "directory_pages", "news_feeds", "trade_fairs"]
FairName = Literal["anuga", "ism", "sial"]
BuyerType = Literal["importer", "distributor", "wholesaler", "retail_chain", "retailer", "brand", "manufacturer", "horeca", "other"]
Badge = Literal["verified", "likely", "unconfirmed", "guessed", "dead"]
Status = Literal["new", "contacted", "sample", "negotiation", "won", "lost", "opted_out"]
Category = Literal["active_demand", "prospect", "needs_contact"]
Department = Literal["purchasing", "management", "sales", "general"]


# ---------- Search tasks ----------
class TaskIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    products: list[Str100] = Field(default_factory=list, max_length=30)
    units: list[Literal["unit1", "unit2"]] = Field(default_factory=list)
    locations: list[Str100] = Field(default_factory=list, max_length=50)
    countries: list[Annotated[str, Field(pattern=r"^[A-Z]{2}$")]] = Field(default_factory=list, max_length=100)
    buyer_types: list[BuyerType] = Field(default_factory=list)
    languages: list[Annotated[str, Field(pattern=r"^[a-z]{2}$")]] = Field(default_factory=list, max_length=10)
    keywords: list[Str100] = Field(default_factory=list, max_length=50)
    exclude_keywords: list[Str100] = Field(default_factory=list, max_length=50)
    sources: list[SourceName] = Field(min_length=1)
    directory_urls: list[HttpUrl] = Field(default_factory=list, max_length=50)
    feed_urls: list[HttpUrl] = Field(default_factory=list, max_length=50)
    fairs: list[FairName] = Field(default_factory=list)
    schedule_minutes: int = Field(1440, ge=60, le=43200)
    keep_rule: Literal["all", "contact_only", "min_score"] = "all"
    keep_min_score: int = Field(70, ge=0, le=100)
    min_score: int = Field(40, ge=0, le=100)
    max_companies_per_run: int = Field(30, ge=1, le=200)
    enabled: bool = True


class TaskOut(TaskIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    directory_urls: list[str]
    feed_urls: list[str]
    fairs: list[str] = Field(default_factory=list)
    next_run_at: datetime

    @field_validator("fairs", mode="before")
    @classmethod
    def _fairs_list(cls, v):
        return v or []
    last_run_at: datetime | None
    created_by: str | None
    created_at: datetime


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    task_id: int
    source: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    found: int
    new_leads: int
    error: str | None
    details: dict | None = None


# ---------- Agent ingest ----------
class ContactIn(BaseModel):
    name: Annotated[str, Field(max_length=200)] | None = None
    role: Annotated[str, Field(max_length=200)] | None = None
    department: Department | None = None
    email: Annotated[str, Field(max_length=254)] | None = None
    email_badge: Badge | None = None
    phone: Annotated[str, Field(max_length=40)] | None = None
    phone_type: Annotated[str, Field(max_length=20)] | None = None
    phone_badge: Badge | None = None
    whatsapp: bool = False


class LeadIn(BaseModel):
    external_key: Annotated[str, Field(min_length=1, max_length=200)]
    task_id: int | None = None
    source: Annotated[str, Field(max_length=50)]
    kind: Literal["active_demand", "tender", "prospect"] = "prospect"
    name: Annotated[str, Field(min_length=1, max_length=300)]
    website: Annotated[str, Field(max_length=500)] | None = None
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] | None = None
    city: Annotated[str, Field(max_length=200)] | None = None
    address: Annotated[str, Field(max_length=500)] | None = None
    buyer_type: BuyerType | None = None
    products: list[Str100] = Field(default_factory=list, max_length=30)
    units: list[Literal["unit1", "unit2"]] = Field(default_factory=list)
    description: Annotated[str, Field(max_length=2000)] | None = None
    contact_form_url: Annotated[str, Field(max_length=500)] | None = None
    social_links: dict[Annotated[str, Field(max_length=30)], Annotated[str, Field(max_length=500)]] = Field(default_factory=dict)
    contacts: list[ContactIn] = Field(default_factory=list, max_length=20)
    evidence_url: Annotated[str, Field(max_length=1000)] | None = None
    snippet: Annotated[str, Field(max_length=2000)] | None = None
    requirement: Annotated[str, Field(max_length=2000)] | None = None

    @field_validator("website", "contact_form_url", "evidence_url")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        if v and not v.lower().startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL")
        return v

    @field_validator("social_links")
    @classmethod
    def _social_http_only(cls, v: dict) -> dict:
        return {k: u for k, u in v.items() if u.lower().startswith(("http://", "https://"))}


class IngestRequest(BaseModel):
    leads: list[LeadIn] = Field(max_length=200)


class IngestResult(BaseModel):
    results: dict[str, str]  # external_key -> added | merged | seen | suppressed | blocked | skipped
    review: list[str] = []   # the "added" ones that went to the Review queue


class RunReport(BaseModel):
    task_id: int
    source: Annotated[str, Field(max_length=50)]
    started_at: datetime
    finished_at: datetime
    status: Literal["ok", "failed"]
    found: int = 0
    new_leads: int = 0
    error: Annotated[str, Field(max_length=1000)] | None = None
    details: dict | None = None

    @field_validator("details")
    @classmethod
    def _details_small(cls, v: dict | None) -> dict | None:
        if v is not None and len(json.dumps(v, default=str)) > 8000:
            raise ValueError("details too large")
        return v


class Heartbeat(BaseModel):
    version: Annotated[str, Field(max_length=50)]
    info: dict = Field(default_factory=dict)


class AgentTask(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    products: list[str]
    units: list[str]
    locations: list[str]
    countries: list[str]
    buyer_types: list[str]
    languages: list[str]
    keywords: list[str]
    exclude_keywords: list[str]
    sources: list[str]
    directory_urls: list[str]
    feed_urls: list[str]
    fairs: list[str] = Field(default_factory=list)
    max_companies_per_run: int

    @field_validator("fairs", mode="before")
    @classmethod
    def _fairs_list(cls, v):
        return v or []


class AgentTasksResponse(BaseModel):
    tasks: list[AgentTask]
    blocked_domains: list[str]
    blocked_names: list[str]


# ---------- Dashboard ----------
class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str | None
    role: str | None
    department: str | None
    email: str | None
    email_badge: str | None
    phone_e164: str | None
    phone_type: str | None
    phone_badge: str | None
    whatsapp: bool
    dead_reason: str | None


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    task_id: int | None
    source: str
    kind: str
    url: str | None
    snippet: str | None
    requirement: str | None
    found_at: datetime


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    contact_id: int | None
    user_id: str | None
    type: str
    body: str | None
    created_at: datetime


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    domain: str | None
    website: str | None
    country: str | None
    city: str | None
    address: str | None
    buyer_type: str | None
    products: list[str]
    units: list[str]
    category: str
    score: int
    score_reasons: list[str]
    status: str
    assigned_to: str | None
    in_review: bool
    possible_duplicate_of: int | None
    nurture_until: date | None
    feedback: str | None
    follow_up_at: datetime | None
    contact_form_url: str | None
    social_links: dict
    created_at: datetime
    updated_at: datetime
    alert_at: datetime | None = None
    contacts: list[ContactOut]


class PortalState(BaseModel):
    """Send to portal (portal.py): waiting | sent | duplicate | refused | failed."""
    status: str
    reason: str = ""
    sent_at: datetime | None = None
    tries: int = 0


class CompanyDetail(CompanyOut):
    description: str | None
    evidence: list[EvidenceOut]
    activities: list[ActivityOut]
    portal: PortalState | None = None  # None = never sent


class PortalSendIn(BaseModel):
    company_ids: Annotated[list[int], Field(min_length=1, max_length=200)]


class CompanyPage(BaseModel):
    total: int
    items: list[CompanyOut]


class AlertPage(BaseModel):
    now: datetime
    items: list[CompanyOut]
    more: bool


class LeadPatch(BaseModel):
    status: Status | None = None
    assigned_to: Annotated[str, Field(max_length=100)] | None = None
    follow_up_at: datetime | None = None
    nurture_until: date | None = None
    in_review: bool | None = None


class ActivityIn(BaseModel):
    type: Literal["note", "call", "email", "whatsapp", "feedback", "wrong_number", "bounce"]
    body: Annotated[str, Field(max_length=10000)] | None = None
    contact_id: int | None = None
    feedback: Literal["good", "bad"] | None = None


class BlockIn(BaseModel):
    type: Literal["customer", "competitor", "manufacturer", "domain", "keyword"]
    value: Annotated[str, Field(min_length=1, max_length=300)]
    note: Annotated[str, Field(max_length=300)] | None = None


class BlockOut(BlockIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class FairContactsIn(BaseModel):
    """Fair contacts CSV (fair_contacts.py): people met at a fair who agreed to be contacted."""
    fair: Annotated[str, Field(min_length=2, max_length=60)]  # e.g. "Gulfood 2027"
    method: Literal["badge_scan", "business_card", "meeting"] = "badge_scan"
    csv: Annotated[str, Field(min_length=1, max_length=2_000_000)]  # the file's text
