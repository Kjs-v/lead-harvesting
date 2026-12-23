# KJS Lead Agent

Finds buyers for KJS India on public websites worldwide and puts them in a **Leads** section of the KJS website, so the sales team can contact them directly instead of searching by hand.

- **Design:** [LEAD_AGENT_ARCHITECTURE.md](LEAD_AGENT_ARCHITECTURE.md)
- **Merging into the main site:** [backend/INTEGRATION.md](backend/INTEGRATION.md)
- **Deploying on the production server (kjs-prod, behind its Nginx):** [deploy/DEPLOY.md](deploy/DEPLOY.md)

## What is in this folder

| Folder | Runs on | What it is |
|---|---|---|
| `backend/app/leads/` | Website VPS (FastAPI) | Leads module: database tables, dashboard API, private agent API, duplicate merge, scoring |
| `backend/app/main.py` | Local testing only | Small host app so the module runs on its own |
| `backend/migrations/` | Website DB | PostgreSQL script for the `leads_*` tables |
| `frontend/src/leads/` | Website (React) | Leads pages: Active demand, Prospects, Needs contact, Review, Search tasks, Block list, Reports |
| `agent/` | Agent VPS (Docker) | The agent: sources, polite crawler, extraction, checks, sends leads to the website |

## What works in version 0.1

| Area | Status |
|---|---|
| Sources | ✅ OpenStreetMap (businesses by city) · ✅ Wikidata (companies by country) · ✅ Web search via your own SearXNG (multi-language queries) · ✅ Directory pages (embassy importer lists, fair exhibitor lists, chamber lists; HTML and PDF) |
| Website reading | ✅ Home + up to 5 Contact/About/Team/Products pages per company; robots.txt; 1 request per 5 s per site; blocked sites (LinkedIn, Facebook, Alibaba…) never opened · ✅ Optional headless browser (Playwright) for JavaScript websites, used only when the normal read finds no email or phone (`AGENT_BROWSER=1`) |
| Extraction | ✅ Emails (incl. "name [at] domain" and Cloudflare-hidden), phones (country-aware), WhatsApp links, social links, contact forms, products, buyer type, unit (multi-language keywords) |
| AI (optional) | ✅ Local Ollama refines buyer type/products/names when configured; rules-only otherwise. AI never supplies emails or phones |
| Checks | ✅ Email: domain accepts mail, disposable/placeholder filter · ✅ Phone: valid number, mobile/landline, country · Badges: Likely / Unconfirmed / Guessed / Dead |
| Website side | ✅ Duplicate merge (domain, email, phone, fuzzy name → review), scoring with reasons, 3 lists, review queue, block list, opt-out suppression, Unit 2 nurture date, pipeline status, notes, follow-ups, feedback, CSV export, reports, agent status |
| Security | ✅ Agent API HMAC-signed with time window; SSRF guard (no private IPs, re-checked on every redirect); size and time limits; CSV formula escaping |

## New in version 0.3

| Area | Status |
|---|---|
| Contacts | ✅ Department of each email (purchase@ → Purchasing, md@ → Management, sales@, info@), named people with job titles in several languages (MD, GM, Purchase Manager, Einkaufsleiter, Responsable Achats…), an email/phone linked to a person only when printed in their own card. Purchasing first. Name-only people kept ("MD: Jane Doe"). Reads Leadership/Board/Impressum pages |
| Official lists and PDFs | ✅ Split per company even when the PDF lost its blank lines; the list owner's own contacts (embassy, chamber, page header/footer) left out. Optional AI says which lines are which company; contacts still read by rules |
| New source | ✅ News and buy-request feeds (RSS / Atom): buy-lead sites, tender portals and news sites with a feed (not Google Alerts: Google's robots.txt closes it to programs). Only buy requests and tenders for the wanted products |
| Leads page | ✅ Filters "Has purchasing contact", "Has MD/GM name"; department tags; search ignores accents and Turkish İ/ı |
| Fixes | ✅ No lost leads in long website outages · one bad lead no longer blocks a batch · malformed addresses no longer crash a company · alerts for buy requests from known companies and for approvals from Review · Windows batch alerts sound again · Android alerts · duplicate check ~5× faster · CSV date really UTC |

**Not yet built (next phases, see architecture section 20):** site-specific tender readers (UNGM, TED) and trade-fair-specific readers (feeds cover portals that publish RSS), UN Comtrade country suggestions, deep mailbox check (Reacher), AI-drafted first messages, weekly digest email, "similar companies" search.

## New in version 0.4

| Area | Status |
|---|---|
| AI | ✅ Several free AI models in order (Gemini, Groq incl. Qwen, Zhipu GLM, Mistral, Alibaba Qwen, SiliconFlow Qwen, OpenRouter free Qwen/GLM, then local Qwen in Ollama). When one is at its limit or failing, the next one answers; rules are used when none can. Runs show which models answered. Set up: [deploy/DEPLOY.md](deploy/DEPLOY.md), "Free AI models" |

| Trade fairs | ✅ New source "Trade fair exhibitors": Anuga and ISM (Cologne) and SIAL Paris. Reads each fair's public exhibitor catalogue for the task's products and for importers/distributors, in the task's countries; Anuga/ISM give email, phone and website, SIAL gives the website (contacts then come from the company's site). Leads show "Exhibitor at Anuga 2025 · Hall …" and +5 "trade fair exhibitor". Gulfood: its exhibitor list was broken on its own site when built (21 Dec 2026), so not yet |
| LinkedIn | ✅ "Find on LinkedIn" on every lead: links that open LinkedIn people searches (Purchasing, Import, MD/GM, Key account) and the company page in the salesperson's own browser. The agent never opens LinkedIn |

## Try it on this PC

**Easiest:** double-click `start.bat`. It opens the backend, the Leads pages and the agent in three windows, then the browser (token `kjs-test-123`). Close the three "KJS" windows to stop.

Manual steps:

Needs Python 3.12+ and Node 20+.

```bash
# one time
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt -r agent/requirements.txt
cd frontend && npm install && cd ..

# 1) website backend (SQLite file, test login)
cd backend
set LEADS_ADMIN_TOKEN=choose-a-test-token
set LEADS_AGENT_SECRET=<64 random hex characters>
..\.venv\Scripts\python -m uvicorn app.main:app --port 8000

# 2) Leads pages (new terminal): open http://localhost:5173 and enter the test token
cd frontend && npm run dev

# 3) agent (new terminal), same secret as the backend
cd agent
set AGENT_WEBSITE_URL=http://localhost:8000
set AGENT_SECRET=<same 64 hex characters>
..\.venv\Scripts\python -m kjs_agent serve
```

Create a search task on the **Search tasks** page and click **Run now**. The agent picks it up within a minute.

**Test a task without the website:** `python -m kjs_agent try examples/task_nigeria.json --out leads.json` (inside `agent/`).

Web search needs a SearXNG instance (`AGENT_SEARXNG_URL`), and AI needs Ollama (`AGENT_OLLAMA_URL`); both come with the Docker setup below. Without them the agent still works with OpenStreetMap, Wikidata and directory pages, using rules.

## Deploy the agent (agent VPS)

Ubuntu 24.04, 8 vCPU / 32 GB recommended (4 vCPU / 16 GB minimum), Docker installed.

```bash
cd agent
cp .env.example .env          # fill AGENT_WEBSITE_URL, AGENT_SECRET, SEARXNG_SECRET
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:7b
docker compose logs -f agent  # watch it work
```

No ports are opened to the internet. The agent only makes outgoing requests.

## Tests

```bash
cd backend && ..\.venv\Scripts\python -m pytest -q   # 13 tests: ingest, merge, scoring, security, dashboard
cd agent   && ..\.venv\Scripts\python -m pytest -q   # 26 tests: extraction, sorting, safety, sources, pipeline
cd frontend && npm run build                          # type-check + build
cd frontend && npm run test:e2e                       # 13 browser tests (Playwright, uses installed Chrome; own test servers + empty DB)
```
