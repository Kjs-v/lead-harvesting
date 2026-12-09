# KJS Lead Agent: System Architecture

| | |
|---|---|
| **Project** | KJS Lead Agent: AI lead finder built into the KJS India main website |
| **Status** | Version 0.1 built (see section 22 and README.md) |
| **Version** | 0.1 (3 Dec 2026) |
| **Stack** | React (frontend) · FastAPI (backend) · PostgreSQL · Redis · Celery · Ollama · SearXNG |
| **Rule** | Free and open-source software only. The only cost is servers. |

> Items marked **[ASSUMPTION]** are not confirmed yet; see [section 19](#19-open-questions-and-assumptions).

---

## Contents
1. [Purpose](#1-purpose)
2. [Goals and non-goals](#2-goals-and-non-goals)
3. [Who we are looking for](#3-who-we-are-looking-for)
4. [System overview](#4-system-overview)
5. [Components](#5-components)
6. [Lead sources](#6-lead-sources)
7. [Agent pipeline](#7-agent-pipeline)
8. [AI design](#8-ai-design)
9. [Contact verification](#9-contact-verification)
10. [Duplicate detection](#10-duplicate-detection)
11. [Scoring and routing](#11-scoring-and-routing)
12. [Data model](#12-data-model)
13. [APIs](#13-apis)
14. [Frontend (React)](#14-frontend-react)
15. [Deployment](#15-deployment)
16. [Security](#16-security)
17. [Legal and crawling rules](#17-legal-and-crawling-rules)
18. [Monitoring and success measures](#18-monitoring-and-success-measures)
19. [Open questions and assumptions](#19-open-questions-and-assumptions)
20. [Build phases](#20-build-phases)
21. [Risks](#21-risks)

---

## 1. Purpose

The sales team spends many hours searching websites around the world for buyers. The **Lead Agent** does that searching automatically:

1. A salesperson describes **who they want**, for example "importers of cream wafers in Nigeria, Ghana, Kenya".
2. The agent searches free sources across the internet every day.
3. It finds matching companies and their **name, company, email, phone and product**, and checks whether the contacts work.
4. Results appear in the **Leads** section of the KJS website, ready for sales to contact directly.

## 2. Goals and non-goals

### Goals
- Find **active buyers** (people asking to buy now) and **prospects** (companies that fit the buyer type) worldwide.
- For each lead, collect: **company, contact name, email, phone/WhatsApp, product wanted or sold, country**, and the page where it was found.
- **Verify** contacts as far as free tools allow, and show a clear status badge.
- Run **24/7 on a schedule** with no manual searching.
- Live **inside the existing website** (React + FastAPI); leads stay only in the website.
- Use **only free and open-source** software.

### Non-goals (deliberately excluded)
- **No scraping of login-protected or prohibited sites** (LinkedIn, Facebook, Instagram, X, Alibaba/IndiaMART member areas). Only their public links are stored when a company's own website shows them.
- **No automatic bulk emailing or WhatsApp messaging.** Sales sends every message; the system only drafts.
- **No guarantee that a phone is "switched on".** Free tools can't do it (see [section 9](#9-contact-verification)).
- **No supplier or vendor leads** for now.

## 3. Who we are looking for

| Business line | Products | Ideal buyers |
|---|---|---|
| **Unit 1** (running) | Stick packs, 3-in-1 coffee, beverages, malt drinks, chocolate drinks, powder blends, seasonings | Coffee, beverage, nutrition and FMCG brands; importers; hotels, restaurants and cafés |
| **Unit 2** (production from **March 2027**) | Biscuits, wafers, chocolate bars, confectionery, marshmallow, layer cakes, cupcakes | Importers, distributors, wholesalers, supermarket chains (private label), brands without a factory |
| **Own brands + private label** | Both | Distributors of KJS brands, **and** brands wanting their own label made |
| **Tenders** | Biscuits, nutrition powders | UN, WFP, governments, NGOs |

**Markets:** worldwide.

## 4. System overview

The system runs on **two servers**:

- **Website VPS (existing):** the user interface and the source of truth.
- **Agent VPS (new):** all searching, crawling, AI and verification, kept apart so heavy work never slows the website or damages its IP reputation.

```mermaid
flowchart LR
  subgraph WEB["Website VPS (existing)"]
    UI["React admin<br/>Leads pages"]
    API["FastAPI<br/>+ leads module"]
    DB[("PostgreSQL<br/>leads schema")]
    UI <--> API <--> DB
  end

  subgraph AGENT["Agent VPS (new, separate IP)"]
    SCH["Scheduler"]
    Q[("Redis queue")]
    W["Celery workers<br/>collect · crawl · extract · verify"]
    ADB[("Agent PostgreSQL<br/>crawl cache, raw data")]
    LLM["Ollama<br/>local AI models"]
    SX["SearXNG<br/>search"]
    RE["Reacher<br/>email check"]
    SCH --> Q --> W
    W <--> ADB
    W --> LLM
    W --> SX
    W --> RE
  end

  NET(("Public internet<br/>free sources"))
  W -->|"polite crawling"| NET
  API <-->|"Private signed API<br/>(HTTPS + HMAC)"| SCH
  W -->|"Finished leads"| API
```

**Main design decision:** the agent **never touches the website database directly**. It fetches tasks and sends finished leads through a **private, signed internal API**. If the agent server has a problem, the website and its data stay safe.

## 5. Components

### 5.1 Website side (existing VPS)

| Component | Technology | Responsibility |
|---|---|---|
| **Leads module** | FastAPI router `app/leads/` **[ASSUMPTION: folder layout]** | Dashboard API, search-task management, internal agent API |
| **Leads schema** | PostgreSQL tables `leads_*` | Companies, contacts, evidence, tasks, activity, block lists |
| **Leads pages** | React (existing admin) | Active demand, Prospects, Needs contact, Lead detail, Tasks, Review queue, Reports |
| **Notifications** | FastAPI background job + existing email setup | Alerts for 🔥 active demand, weekly digest |

### 5.2 Agent side (new VPS)

All services run in **Docker Compose** with memory and CPU limits.

| Service | Technology (open source) | Responsibility |
|---|---|---|
| `scheduler` | Python | Fetches tasks from the website every minute and queues due jobs |
| `worker-collect` | Celery + httpx | Runs source connectors (section 6) |
| `worker-crawl` | Crawl4AI / Playwright + httpx | Reads company websites politely |
| `worker-ai` | Celery + Ollama client | Writes queries, sorts pages, extracts fields |
| `worker-verify` | Python + Reacher + `phonenumbers` | Verifies email and phone |
| `worker-sync` | Python | Sends finished leads to the website; pulls feedback |
| `redis` | Redis | Job queue and per-domain rate limits |
| `agent-db` | PostgreSQL + `pgvector` | Crawl cache, raw pages, found companies before sync, AI embeddings |
| `ollama` | Ollama | Local AI models (section 8) |
| `searxng` | SearXNG | Web search, private and unreachable from the internet |
| `reacher` | check-if-email-exists (AGPL-3.0) | Mailbox check over SMTP |

### 5.3 Code layout (one repository with the website)

```
backend/
  app/leads/                 # Runs on the WEBSITE VPS
    router_dashboard.py      # /api/leads/*      (staff only)
    router_internal.py       # /internal/agent/* (agent only, HMAC)
    models.py  schemas.py  service.py  scoring.py
agent/                       # Runs on the AGENT VPS
  scheduler.py
  connectors/                # One file per source (section 6)
    base.py  searxng.py  osm.py  wikidata.py  embassy_lists.py
    buyleads.py  tenders_ungm.py  tenders_ted.py  rss_alerts.py
    trade_fairs.py  comtrade.py
  pipeline/
    filter.py  crawl.py  extract.py  classify.py
    verify.py  dedupe.py  score.py  sync.py
  ai/        prompts/  ollama_client.py
  safety/    robots.py  ratelimit.py  url_guard.py  denylist.py
  docker-compose.yml
frontend/src/pages/leads/    # React pages (section 14)
```

**Connector interface:** every source implements the same contract, so new sources plug in without changing the pipeline:

```python
class Connector:
    name: str
    kind: Literal["active_demand", "prospect", "market_data"]
    min_interval_minutes: int

    def run(self, task: SearchTask, cursor: str | None) -> ConnectorResult:
        """Return raw findings + new cursor. Must be safe to re-run."""
```

## 6. Lead sources

All sources are **free**. Only public pages and official free APIs are used.

| # | Source | Kind | Method | How often | Main data |
|---|---|---|---|---|---|
| 1 | **Public buy-lead pages** on free B2B sites | 🔥 Active demand | Crawl public listing pages (where robots.txt allows) | Hourly | Product, quantity, country, sometimes contact |
| 2 | **Google Alerts / news RSS** ("looking for wafer supplier", etc.) | 🔥 Active demand | RSS | Hourly | Requests, launches, news |
| 3 | **Tenders:** UNGM, WFP, EU TED API, government portals | 🔥 Active demand | Official API / RSS / pages | Daily | Product, quantity, deadline, buyer |
| 4 | **Indian embassy "list of importers" pages**, Export Promotion Councils, India Trade Portal | 🎯 Prospect | Crawl pages + PDFs | Monthly | Importer name, contact, products |
| 5 | **Chamber of commerce / trade association directories** | 🎯 Prospect | Crawl public pages | Monthly | Company, contacts |
| 6 | **Trade fair exhibitor lists** (Gulfood, ISM, SIAL, Anuga, Aahar, Fancy Food) | 🎯 Prospect | Crawl public lists | Per fair | Brand / distributor, country, website |
| 7 | **OpenStreetMap** (wholesalers, distributors, supermarkets) | 🎯 Prospect | Overpass API | Weekly | Company, address, sometimes phone and website |
| 8 | **Wikidata** (food companies by country) | 🎯 Prospect | SPARQL API | Monthly | Company, website, country |
| 9 | **Web search** (multi-language) | 🎯 Prospect + 🔥 | SearXNG, low volume | Daily per task | Company websites |
| 10 | **Company websites** (for every company found) | Enrichment | Crawl Contact/About/Team/Products | On discovery, then every 90 days | Email, phone, WhatsApp, names, products, social links |
| 11 | **UN Comtrade** | Market data | Free API | Monthly | Top importing countries per product (HS 1905, 1806, 1704, 2101, 1901) |

**Product codes (HS) used for market targeting:**

| HS code | Products |
|---|---|
| 1905 | Biscuits, wafers, cakes |
| 1806 | Chocolate |
| 1704 | Confectionery, marshmallow |
| 2101 | Coffee mixes |
| 1901 | Malt drinks, food preparations |

## 7. Agent pipeline

```mermaid
flowchart TD
  T["Search task<br/>(products, countries, buyer types, languages)"] --> M["1. Target markets<br/>UN Comtrade suggests countries"]
  M --> C["2. Collect<br/>connectors in section 6"]
  C --> F["3. Fast filter<br/>keyword rules, block lists, denylist"]
  F -->|"~80% dropped free"| X1(("Dropped"))
  F --> A["4. AI sort (small model)<br/>buyer type? product match?"]
  A -->|"No match"| X2(("Dropped"))
  A --> W["5. Read company website<br/>Contact / About / Team / Products"]
  W --> E["6. Extract<br/>regex + AI: email, phone, WhatsApp, names, products"]
  E --> V["7. Verify<br/>section 9"]
  V --> D["8. Dedupe<br/>section 10"]
  D --> S["9. Score + split<br/>🔥 Active demand / 🎯 Prospect / 📭 Needs contact"]
  S --> G{"10. Quality gate<br/>score ≥ threshold?"}
  G -->|Yes| OUT["Send to website → Sales list + alert"]
  G -->|No| RQ["Review queue"]
  OUT --> FB["11. Feedback<br/>Good/Bad, bounces, wrong number"]
  FB -.->|"improves filters, prompts, scoring"| F
```

### Step details

| Step | What happens | Notes |
|---|---|---|
| 1. Target markets | For "Prospect" tasks with "any country", suggest the top importing countries for the product | Uses UN Comtrade data, cached monthly |
| 2. Collect | Connectors run on schedule, each with a cursor so nothing is fetched twice | Results stored raw in the agent DB first |
| 3. Fast filter | Drops pages without product or buyer keywords (multi-language); drops block-listed companies, competitors and manufacturers; drops denylisted domains | Free and instant; protects the slow AI |
| 4. AI sort | Small model answers: is this a company? which buyer type? does it match the task's products? which unit? | Structured JSON output |
| 5. Read website | Up to **8 pages per company** (home, contact, about, team, products, impressum/legal) | Polite crawling (section 17) |
| 6. Extract | **Regex first** (emails, phones, `wa.me` links, `mailto:`, `tel:`), then **AI** for names, roles, products, quantities | Also decodes common email obfuscation such as "name [at] domain" |
| 7. Verify | Email and phone checks plus activity signals | Section 9 |
| 8. Dedupe | Merge with existing company if it matches | Section 10 |
| 9. Score | 0–100 and category | Section 11 |
| 10. Quality gate | Below the threshold goes to the review queue, not to sales | Threshold set per task (default 50) |
| 11. Feedback | Sales "Good/Bad", email bounces and "wrong number" flow back | Adjusts scoring weights and block lists |

### What if no email or phone is found?

The lead is **kept** in a separate **📭 Needs contact** list with company, website, country, products, address, contact-form link, WhatsApp link, social page links and a **guessed email** (`info@` / `sales@`) marked *"Guessed, unverified"*. It is **re-searched every 30 days** and moves to the sales list automatically once a contact is found. Each task can choose instead: *keep all*, *keep only with contact*, or *keep without contact if score ≥ N*.

## 8. AI design

All AI runs **locally on the agent VPS with Ollama**: free, private, and no data leaves the server.

| Job | Model (open source) **[ASSUMPTION: final choice after testing]** | Why |
|---|---|---|
| Sort pages (match / no match, buyer type) | `qwen2.5:3b` | Fast on CPU; handles many pages |
| Extract fields (names, roles, products, quantity) | `qwen2.5:7b` | More accurate; used only on pages that passed sorting |
| Write search queries in many languages | `qwen2.5:7b` | Good multilingual ability |
| Translate foreign text to English | `qwen2.5:7b` | For the sales team |
| Similar-company search, fuzzy dedupe | `nomic-embed-text` (embeddings, stored in pgvector) | Cheap similarity search |
| Draft first message in buyer's language (Phase 3) | `qwen2.5:7b` | Sales reviews before sending |

**How to keep AI fast on a CPU server:**
1. **Funnel:** rules drop most pages before AI sees them; the small model handles the rest; the large model only reads pages that passed.
2. **Short inputs:** send only the cleaned main text of a page (Markdown from Crawl4AI), capped at about 3,000 words.
3. **Structured output:** every prompt returns **JSON validated with Pydantic**. Invalid answers are retried once, then sent to the review queue.
4. **Night batches:** big jobs (monthly directories, re-checks) run overnight.
5. **Cache:** the same page is never processed twice unless its content changed (content hash).

**AI never invents contacts.** Emails and phones must appear in the page text (found by regex or quoted by the AI and then confirmed in the text). Anything not found in the source is rejected, except the clearly labelled guessed email.

## 9. Contact verification

| Level | Email | Phone |
|---|---|---|
| **1. Basic** (always) | Valid format; domain has mail (MX) records; not a disposable domain (open-source list); flags role addresses (`info@`, `sales@`) | Valid number for its country, mobile or landline, country code (`phonenumbers` / libphonenumber) |
| **2. Activity signals** (always) | Found on the company's own current website; same email on 2+ sources | `wa.me` WhatsApp link on their site; on a page updated recently; same number on 2+ sources |
| **3. Deep check** (optional, slow) | Mailbox check over SMTP with **Reacher**, from the agent VPS only, rate-limited per mail domain | — |
| **4. Real-world use** | Bounce report marks the address dead | Sales clicks "Wrong number" to mark it dead |

**Badges shown to sales:**

| Badge | Meaning |
|---|---|
| 🟢 **Verified** | Passed level 1 and level 3 (email), or level 1 and 2+ strong signals (phone) |
| 🟡 **Likely** | Passed level 1, with some activity signals |
| ⚪ **Unconfirmed** | Format OK, but cannot be confirmed (for example the mail server accepts all addresses) |
| 🟠 **Guessed** | Not found on any page; pattern-based guess |
| 🔴 **Dead** | Failed checks, bounced, or reported wrong |

**Limits (free tools):** a phone cannot be confirmed as switched on, and some mail servers accept every address. Deep checks need **outbound port 25** open on the agent VPS **[ASSUMPTION]**. Contacts are **re-verified every 90 days**.

## 10. Duplicate detection

The same company often appears from several sources. Matching order:

1. **Website domain** (normalised: no `www.`, lowercase). This is the strongest match.
2. **Email** (exact, lowercase).
3. **Phone** (E.164 format, for example `+2348031234567`).
4. **Company name + country** (normalised: no "Ltd/LLC/Pvt/SARL", no punctuation), then a fuzzy match with `rapidfuzz` ≥ 92 plus an embedding similarity check.

On a match, records are **merged**: blanks are filled, every source is kept as **evidence**, and the best score wins. Uncertain matches (fuzzy only) are flagged **"Possible duplicate"** for a person to confirm.

**Chain stores:** branches sharing a head-office phone stay separate companies when their domains or addresses differ.

## 11. Scoring and routing

### Score (0–100)

| Factor | Points |
|---|---|
| **Demand:** active buy request | +40 |
| **Demand:** tender | +35 |
| **Demand:** prospect only | +10 |
| **Fit:** product matches the task (Unit 1 or Unit 2) | up to +20 |
| **Fit:** buyer type is importer, distributor or chain | +10 |
| **Contact:** verified email | +15 (likely +8) |
| **Contact:** verified phone or WhatsApp | +15 (likely +8) |
| **Contact:** named person with role | +5 |
| **Market:** country in the task's priority list | +5 |
| **Freshness:** posted or updated in the last 30 days | +5 |
| **Feedback:** similar leads marked "Bad" | −10 to −30 |

Each score stores its **reasons** (for example "+40 active request · +15 verified email · +20 wafers match") so sales can see why.

### Routing
- **Category:** 🔥 *Active demand* · 🎯 *Prospect* · 📭 *Needs contact*.
- **Unit tag:** Unit 1, Unit 2 or both. Unit 2 leads before March 2027 also get **"Nurture until launch"**.
- **Assignment:** by rules on country or region and unit (for example Africa → salesperson A) **[ASSUMPTION: rules to be supplied]**.
- **Alerts:** 🔥 active demand above score 70 → instant email to the assigned salesperson; others → daily list and weekly digest.

## 12. Data model

### 12.1 Website database (`leads_*` tables, PostgreSQL)

```mermaid
erDiagram
  leads_search_tasks ||--o{ leads_task_runs : has
  leads_search_tasks ||--o{ leads_evidence : found
  leads_companies ||--o{ leads_contacts : has
  leads_companies ||--o{ leads_evidence : "found in"
  leads_companies ||--o{ leads_activities : has
  leads_companies }o--|| users : "assigned to"
  leads_contacts ||--o{ leads_activities : about
```

| Table | Main columns |
|---|---|
| `leads_search_tasks` | id, name, products[], units[], countries[], buyer_types[], languages[], keywords, exclude_keywords, sources[], schedule, keep_rule, min_score, enabled, created_by, created_at |
| `leads_task_runs` | id, task_id, source, started_at, finished_at, status, found, new_leads, error |
| `leads_companies` | id, name, normalized_name, domain, country, city, address, buyer_type, products_sold[], units[], category (active/prospect/needs_contact), score, score_reasons, status (new/contacted/sample/negotiation/won/lost/opted_out), assigned_to, nurture_until, last_verified_at, created_at, updated_at |
| `leads_contacts` | id, company_id, name, role, email, email_badge, phone_e164, phone_type, phone_badge, whatsapp, social_links (json), contact_form_url, is_guessed, dead_reason, last_verified_at |
| `leads_evidence` | id, company_id, task_id, source, url, found_at, snippet, requirement (product + quantity text), raw_ref |
| `leads_activities` | id, company_id, contact_id, user_id, type (note/status/call/email/whatsapp/feedback), body, created_at |
| `leads_blocklist` | id, type (customer/competitor/manufacturer/domain/keyword), value, note |
| `leads_suppression` | key_hash (SHA-256 of email/phone/domain), reason (opt-out/deleted), created_at |
| `leads_settings` | key, value (thresholds, alert rules, assignment rules) |

### 12.2 Agent database (agent VPS)

| Table | Purpose |
|---|---|
| `pages` | url, domain, content_hash, fetched_at, status, cleaned text (kept 30 days) |
| `domain_state` | robots.txt cache, crawl delay, last fetch, error count, blocked flag |
| `candidates` | companies found but not yet sent: fields, stage, score, embedding (pgvector) |
| `connector_cursors` | task_id, source, cursor, last_success |
| `sync_outbox` | finished leads waiting to be sent (retries if the website is down) |

**Data retention:** raw page text is deleted after 30 days. Lead data stays until deleted or opted out. Opt-outs are kept only as **hashes** in `leads_suppression` so the agent never collects them again.

## 13. APIs

### 13.1 Dashboard API (staff only, existing website login)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/leads` | List with filters: category, unit, product, country, buyer type, score, badge, status, assignee, task, search, page |
| GET | `/api/leads/{id}` | Company + contacts + evidence + activities |
| PATCH | `/api/leads/{id}` | Status, assignee, nurture date |
| POST | `/api/leads/{id}/activities` | Note, call or email log, feedback (good/bad), wrong number |
| POST | `/api/leads/{id}/merge` | Merge a possible duplicate |
| DELETE | `/api/leads/{id}` | Delete and add to suppression |
| GET | `/api/leads/export.csv` | Excel export (formula-injection safe) |
| GET/POST/PATCH/DELETE | `/api/leads/tasks` | Search tasks |
| POST | `/api/leads/tasks/{id}/run` | Run now |
| GET | `/api/leads/tasks/{id}/runs` | Run history and errors |
| GET/POST/DELETE | `/api/leads/blocklist` | Block lists |
| GET | `/api/leads/review` | Review queue |
| GET | `/api/leads/reports` | Counts per source, country, salesperson; conversion |

**Roles [ASSUMPTION]:** *Sales* sees assigned leads plus the unassigned pool; *Manager* sees everything and manages tasks, block lists and settings.

### 13.2 Internal agent API (agent VPS only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/internal/agent/tasks` | Enabled tasks + settings + block lists + suppression hashes |
| POST | `/internal/agent/leads` | Batch upsert of finished leads (idempotent by agent lead ID) |
| POST | `/internal/agent/runs` | Report run results and errors |
| GET | `/internal/agent/feedback?since=` | Good/bad, bounces, wrong numbers, merges |
| POST | `/internal/agent/heartbeat` | Agent health for the dashboard |

**Protection:** only reachable from the agent VPS IP (firewall); every request is signed with **HMAC-SHA256** (shared secret, timestamp, 5-minute window); plus HTTPS.

## 14. Frontend (React)

| Page | Contents |
|---|---|
| **🔥 Active demand** | Urgent buy requests and tenders, newest first; deadline shown for tenders |
| **🎯 Prospects** | Table with filters, verification badges and score; bulk assign; export |
| **📭 Needs contact** | Good companies without contact; contact-form, WhatsApp and social links |
| **Lead detail** | Company info, contacts with badges, "Found on" evidence links, requirement text, score reasons, timeline; **WhatsApp / Email / Call** buttons; Good / Bad / Wrong number; notes; status; reminder |
| **Search tasks** | Create or edit a task (products, countries, buyer types, languages, sources, schedule, keep rule); run now; run history and errors |
| **Review queue** | Low-score and uncertain leads; approve, reject or merge |
| **Block lists** | Customers, competitors, manufacturers, domains, keywords |
| **Reports** | Leads per day, per source, per country; % verified; good-rate; won deals per source; hours saved estimate |
| **Agent status** | Last heartbeat, queue size, recent errors |

**WhatsApp button** opens `https://wa.me/<number>?text=<drafted message>`, so sales sends it from their own WhatsApp.

## 15. Deployment

### 15.1 Servers

| | Website VPS (existing) | Agent VPS (new) |
|---|---|---|
| Runs | FastAPI, React build, PostgreSQL | Docker Compose: scheduler, workers, Redis, agent DB, Ollama, SearXNG, Reacher |
| Size | Existing **[ASSUMPTION: enough for extra tables and pages]** | **Minimum 4 vCPU / 16 GB RAM / 100 GB SSD**; recommended 8 vCPU / 32 GB / 200 GB |
| Network | Opens the internal API to the agent IP only | Outbound internet; **port 25 outbound** for deep email checks; **no public inbound ports** except SSH |
| OS | Existing | Ubuntu 24.04 LTS **[ASSUMPTION]** |

### 15.2 Agent services

```yaml
# docker-compose.yml (outline only)
services:
  scheduler:      { restart: always, mem_limit: 256m }
  worker-collect: { restart: always, mem_limit: 1g }
  worker-crawl:   { restart: always, mem_limit: 3g }      # headless browser
  worker-ai:      { restart: always, mem_limit: 512m }
  worker-verify:  { restart: always, mem_limit: 512m }
  worker-sync:    { restart: always, mem_limit: 256m }
  redis:          { restart: always, mem_limit: 512m }
  agent-db:       { image: pgvector/pgvector, restart: always, mem_limit: 2g }
  ollama:         { restart: always, mem_limit: 10g }     # 3b + 7b models
  searxng:        { restart: always, mem_limit: 512m }    # internal network only
  reacher:        { restart: always, mem_limit: 512m }
```

### 15.3 Operations
- **Auto-restart:** Docker `restart: always`; the whole stack starts on boot.
- **Backups:** website DB already backed up **[ASSUMPTION]**, and the `leads_*` tables are included; agent DB nightly dump, 7-day retention.
- **Updates:** images pinned to exact versions; monthly update window.
- **Config:** secrets in `.env` files on each server (never in Git, never in React).

## 16. Security

| Risk | Protection |
|---|---|
| Agent server compromised | No direct access to website DB; only the signed internal API, with limited actions |
| Crawler tricked into internal addresses (SSRF) | URL guard: only `http/https`; resolves DNS and **blocks private, loopback and link-local IPs**; re-checks after redirects; firewall blocks the agent's containers from internal networks |
| Malicious web pages | Headless browser in a container, no file downloads except PDFs from allowlisted sources, size limit 10 MB, timeout 30 s |
| Prompt injection in pages ("ignore instructions…") | AI only returns validated JSON fields; it has **no tools or actions**; extracted contacts must appear in the page text |
| Secrets leaking | `.env` only; masked in the UI; never logged; HMAC secret rotated yearly |
| Dashboard access | Existing website login and roles; all leads APIs require staff role |
| CSV export injection | Cells beginning `= + - @` are escaped |
| Data loss | Backups (15.3); deletions write suppression hashes |

## 17. Legal and crawling rules

### Crawling rules (in `agent/safety/`)
- Respect **robots.txt** and crawl-delay; identify with a clear user agent: `KJSLeadAgent/1.0 (+https://kjsindia.com/bot)` **[ASSUMPTION: create this info page]**.
- **Polite limits:** at most **1 request every 5 s per domain**, about **2 pages/second in total**; back off on errors and HTTP 429.
- **Denylist:** linkedin.com, facebook.com, instagram.com, x.com, tiktok.com, alibaba.com, indiamart.com member pages, and any site whose terms forbid automated access. Links to these are **stored, never opened**.
- No login walls, no CAPTCHA solving, no paywalls.

### Data protection
- Collect **business contact data only**, from **public** pages.
- Store **source and date** for every contact (evidence table).
- **Opt-out and deletion** on request; suppression hashes stop re-collection.
- Laws in scope: **GDPR** (EU/UK), **DPDP Act 2023** (India), **CAN-SPAM** (USA), **CASL** (Canada, strict: consent required before emailing). The system shows a warning on Canadian and EU leads.
- **No automated mass sending.** Sales sends each message.
- **Recommended:** legal review before go-live.

## 18. Monitoring and success measures

### Health
- Agent heartbeat every minute, shown on the **Agent status** page; email alert if missing for 15 minutes.
- Per-source error rates; a source is paused automatically after 5 failures in a row and an alert is sent.
- Queue length and AI processing time.

### Success measures (Reports page)

| Measure | Target after 3 months **[ASSUMPTION: to agree]** |
|---|---|
| New qualified leads per day | 30+ |
| Leads with verified or likely email or phone | 60%+ |
| Leads marked "Good" by sales | 50%+ |
| Reply rate on contacted leads | Track |
| Deals won per source | Track |
| Manual search hours saved per week | Survey the team monthly |

## 19. Open questions and assumptions

| # | Question | Current assumption |
|---|---|---|
| 1 | Which database does the website use? | ✅ **PostgreSQL** (confirmed) |
| 2 | Website code layout (FastAPI folders, React admin, login and roles) | Leads module added as `app/leads/` and admin pages under `/admin/leads` |
| 3 | Is a second (agent) VPS approved? Which provider? | Yes; provider allows outbound port 25 |
| 4 | Size of the current website VPS | Enough for the leads tables and pages |
| 5 | Sales team size, regions and assignment rules | Manual assignment until rules are given |
| 6 | Block list: existing customers and competitors | To be supplied |
| 7 | 3–5 real searches the team does today | Used as the first tasks and test cases |
| 8 | Priority countries and languages | Use UN Comtrade top importers + English, French, Arabic, Spanish, Portuguese, Turkish |
| 9 | Email sending for alerts | Use the website's existing email setup |
| 10 | Bot info page on kjsindia.com | To be created |
| 11 | Who builds: Claude in the website repo, or in-house developers? | ✅ Claude, inside the main website repo (confirmed; waiting for repo access) |

## 20. Build phases

| Phase | Dates | Deliverables | Done when |
|---|---|---|---|
| **0. Setup** | Week 1 | Agent VPS + Docker stack; leads tables; internal API with HMAC; access to the website repo | Agent heartbeat shows on the website |
| **1. MVP** | Dec – mid Jan | Connectors: SearXNG, OpenStreetMap, Wikidata, embassy importer lists, RSS alerts; crawler + safety; regex + AI extraction; basic verification; dedupe; Prospects, Lead detail and Tasks pages | The team's first 3–5 searches produce real leads |
| **2. Smart agent** | Mid Jan – mid Feb | Active demand (buy leads, tenders); trade fairs; UN Comtrade targeting; multi-language queries; scoring + quality gate; review queue; block lists; Needs contact + 30-day retry | 🔥 alerts working; good-rate measured |
| **3. Sales tools** | Mid Feb – March | Pipeline + reminders; feedback learning; deep email checks; reports; Unit 2 nurture; first-message drafts; weekly digest | Unit 2 buyer list ready for the March 2027 launch |
| **4. Improve** | From March | Tune sources, prompts and scoring from reports; add the "similar companies" and "competitor customers" features | Success targets met |

## 21. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Free search engines limit SearXNG | Fewer search results | Search is only one of 11 sources; low volume; caching; rotate engines |
| CPU AI too slow | Backlog of pages | Funnel design; night batches; upgrade RAM/CPU or add a GPU later |
| Port 25 blocked by the VPS provider | No deep email checks | Choose a provider that allows it; otherwise basic and signal checks only |
| Websites change layout | A connector breaks | Generic AI extraction; per-source error alerts; auto-pause |
| Low contact rate for some countries | Many "Needs contact" leads | Retry every 30 days; contact-form and social links; manual outreach |
| Legal complaint | Reputation | Public data only, robots.txt, evidence log, opt-out, no mass sending, legal review |
| Team ignores the tool | No value | Start from the team's own searches; Good/Bad feedback; weekly digest; measure hours saved |

## 22. Implementation notes (version 0.1, built 3 Dec 2026)

Where the first build differs from the design above, and why:

| Design | Version 0.1 | Reason |
|---|---|---|
| Celery + Redis workers | **One async Python process** (`python -m kjs_agent serve`) with a concurrency limit | Fewer moving parts on the agent VPS. Celery can be added if volume grows. |
| Agent PostgreSQL + pgvector | **SQLite** file for agent state (processed companies, outbox) | Only needed for "similar companies" later. |
| Dedupe and scoring on the agent | **On the website** (`service.ingest`) | The website holds all existing leads, feedback and block lists, so duplicates are caught against everything. |
| Crawl4AI / Playwright | **httpx + BeautifulSoup**, plus an optional **Playwright** fallback (added 9 Dec 2026) | Lighter. The browser opens at most 2 pages of a site, only when the normal read found no email or phone (`AGENT_BROWSER=1`). |
| Small + large AI models | **One model** (`qwen2.5:7b`), optional | Rules handle the first filter; AI refines only pages already fetched. |
| Phase 1 sources: embassy lists, RSS | Embassy/fair/chamber lists through the generic **directory pages** source; **RSS not yet** | One source covers any list page or PDF the team provides. |
| Deep email check (Reacher) | **Not yet**; top badge is "Likely" | Phase 3, needs port 25 on the agent VPS. |
| `GET /internal/agent/tasks` | `POST /internal/agent/claim-tasks` | Claiming moves `next_run_at` forward, so a task is never run twice. |

---

*Version 0.1 is built: see README.md. Open questions in [section 19](#19-open-questions-and-assumptions) still apply.*
