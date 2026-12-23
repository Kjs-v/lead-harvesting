# KJS Lead Agent: Project Status and Roadmap

**Last updated:** 17 Dec 2026 (version 0.3.0 on branch `leads-v0.3-contacts-sources`, not yet merged or deployed; PR #2 (0.2.1) merged)

This file says what has been built, what is planned, and which paid tools could make the system better later. Update it whenever the project changes. The full technical design is in [LEAD_AGENT_ARCHITECTURE.md](LEAD_AGENT_ARCHITECTURE.md). How to run it is in [README.md](README.md). How to deploy it is in [deploy/DEPLOY.md](deploy/DEPLOY.md).

---

## 1. What the project is

An agent that searches public websites around the world for **buyers of KJS India products** (Unit 1: coffee, beverages, stick packs; Unit 2: biscuits, wafers, chocolate, cakes). It puts them in a **Leads** section, so the sales team can contact them instead of searching by hand.

- **Free and open-source tools only** (for now).
- The agent **finds and checks** leads. **People send every message.** There is no automatic email or WhatsApp.
- Parts:
  - `agent/`: the search agent (Python)
  - `backend/app/leads/`: the website API (FastAPI)
  - `frontend/src/leads/`: the Leads pages (React)

---

## 0.6 (23 Dec 2026)

- **Worked from the KJS portal:** Admin > Lead harvesting in kjs-global-site shows these screens and does everything
  through the portal, signed as the logged-in person (`backend/app/leads/auth.py`: "portal-user" signatures, the same
  shared secret as Send to portal). The portal's permissions decide who reads, works and manages. This website stays
  for admins with the admin token. Tests: `backend/tests/test_v06_portal_users.py`.

## 0.5 (22 Dec 2026, on branch `leads-v0.4-free-ai-models`)

- **Send to portal:** a button on a lead and on ticked rows. The lead becomes a buyer record in kjs-global-site
  (portal branch `feat/lead-agent-records`). Outbox table `leads_portal_sends`: a lead waits and is tried again
  while the portal is down. Only usable email / phone, never Review or opted-out leads. Setup: deploy/DEPLOY.md
  "Send to portal". Code: `backend/app/leads/portal.py`.
- **Fair contacts:** a tab to import badge scans, business cards and fair meetings (CSV). Rows without consent are
  refused and never stored; each lead keeps a consent note; +10 "met at a trade fair". Managers only.
  Code: `backend/app/leads/fair_contacts.py`.
- **Start from a fair:** on a new search task, pick a fair to fill in the countries around it and the buyer types
  (importer, distributor, wholesaler, retail chain). Fairs never publish visitors, so the agent looks for the same kind
  of companies on the open web. The country lists are our own choice: `frontend/src/leads/fairMarkets.ts`.
- Tests: backend 51, agent 187, e2e 35, all passing on this PC.

## 2. Current status

| Item | Status |
|---|---|
| Version | **0.2.1** (built 10 Dec 2026, waiting to be merged and deployed). The server runs 0.2 |
| Code | On GitHub at `Kjs-v/lead-harvesting`, branch `main` |
| Runs on this PC | ✅ Yes (`start.bat`) |
| Runs on the production server (`kjs-prod`) | ✅ Running at `leads.kjsindia.com` (code in `/var/www/lead-harvesting`). 41 leads by 10 Dec |
| Web search (SearXNG) | Included in the server setup. Off on this PC |
| AI (Ollama, `qwen2.5:3b`) | Optional, **off by default** (the server has limited memory). The agent uses rules only |
| Browser for JavaScript websites (Playwright) | ✅ Built. **On** on this PC (`start.bat`). **Off** on the server until switched on ([deploy/DEPLOY.md](deploy/DEPLOY.md)) |
| Merged into the main kjsindia.com website | ⏳ Not yet. Steps are in [backend/INTEGRATION.md](backend/INTEGRATION.md) |

---

## 3. What has been done

### 1–3 Dec 2026: planning
- Requirements agreed: worldwide buyers, all segments (Unit 1, Unit 2, export, trading), leads kept only on the website (no outside CRM), free tools only.
- Architecture written: [LEAD_AGENT_ARCHITECTURE.md](LEAD_AGENT_ARCHITECTURE.md).

### 3 Dec 2026: version 0.1 built
**Sources**
- OpenStreetMap: wholesalers, supermarkets, import/export offices and distributors in chosen cities.
- Wikidata: food, beverage and retail companies by country.
- Web search through our own SearXNG: up to 12 searches per run, in several languages.
- Directory pages: embassy importer lists, trade fair exhibitor lists, chamber lists (HTML and PDF).

**Reading websites**
- Reads the home page plus up to 5 Contact, About, Team and Products pages per company.
- Follows robots.txt and waits 5 seconds between pages of the same site.
- Never opens blocked sites (LinkedIn, Facebook, Alibaba…).
- Safety guard: never reads private network addresses.

**What it takes from each website**
- Emails, including "name [at] domain" forms and emails hidden by Cloudflare.
- Phone numbers, WhatsApp links, social links and contact forms.
- Products, buyer type and unit, using keywords in several languages.
- With AI on: buyer type, products and people's names are refined.

**Contact checks**
- Email: the domain can receive mail; disposable and placeholder addresses are dropped.
- Phone: valid number, mobile or landline.
- Badges: Likely / Unconfirmed / Guessed / Dead.

**Website side**
- Duplicate merge (by domain, email, phone, or a similar name, which goes to review).
- Score from 0 to 100, with reasons.
- Three lists: Active demand, Prospects, Needs contact. Plus a review queue.
- Block list, opt-out, Unit 2 nurture date, pipeline status, notes, follow-ups, Good/Bad feedback.
- CSV export, reports, and an agent online/offline status.

**Security**
- The agent API is signed with HMAC and only accepted within a short time window.
- CSV formula escaping.

**Search tasks**
- Products, countries, cities, languages, buyer types and sources for each task.
- How often it runs (1 hour to 30 days), max companies per run, review score, and what to do with leads that have no contact.

### 4–7 Dec 2026: server deployment
- Server: Hostinger KVM 2 (2 vCPU / 8 GB), the shared production server `kjs-prod` running AlmaLinux 10.
- Leads runs in its own Docker containers on `127.0.0.1:8082` behind the server's Nginx, at `leads.kjsindia.com`.
- Every container has CPU and memory limits, so the main website always keeps room.
- Nightly backups, keeping the last 14 days.
- Code pushed to GitHub (7 Dec).

### 9 Dec 2026: improvements (not yet committed)
- **Lead lists refresh by themselves:** every 60 seconds while the page is open, and at once when you come back to the tab.
- **"Date found" filter:** Any time / Today / Yesterday / Last 7 days / Last 30 days / Choose dates. It uses India time.
- **"Date found" column:** added to every lead list. The CSV export gets a "Date found (UTC)" column.
- New backend test for the date filter. All 14 tests pass.
- **Headless browser (Playwright + Chromium) for JavaScript websites:**
  - **When:** used only when the normal fast read finds **no email or phone** on a company's site.
  - **How much:** opens at most 2 pages (home, then the best Contact/About page), one at a time. It stops as soon as it finds a contact.
  - **Same rules as the normal read:** robots.txt, a 5-second delay per site, and the private-address guard on every request, redirects included. Images and fonts are skipped.
  - **Switch:** `AGENT_BROWSER=1`. Optional in the Docker build (`WITH_BROWSER`, about 300 MB). Needs about 500 MB more memory.
  - **Tested:** on a real JavaScript test page, the normal read saw 17 words and the browser saw 259. 3 new tests; all 29 agent tests pass.
- **Leads arrive as soon as they're found:**
  - The agent sends each lead to the website the moment that company is checked, instead of all at the end of the run.
  - If the website can't be reached, leads wait safely in the agent's outbox. It tries again after 1 minute and at the end of the run, and none are lost.
- **Browser pop-up alerts:**
  - A **"Turn on alerts"** button on the Leads page.
  - When a **buyer request (Active demand)** or a lead scoring **80+** arrives, a pop-up shows on the computer within about 30 seconds, even if the tab is in the background. Clicking it opens the lead.
  - It's set per computer and browser, and only for leads that arrive after the page was opened.
  - New tests: 1 agent and 1 browser test. All pass (30 agent, 14 backend, 14 browser).
- **Code review fixes (6 problems found by `/code-review`, all fixed and tested):**
  1. A browser crash no longer loses leads. The browser restarts, and turns itself off after 3 crashes.
  2. **Security:** page scripts can no longer open WebSockets, which would have skipped the private-address guard. WebRTC is also limited.
  3. Every file the browser loads goes through the agent's own size-limited downloader: at most 5 MB a file and 15 MB a page.
  4. Sending a lead no longer holds up the workers that read websites, so a slow website doesn't slow the run.
  5. Alerts read all new leads (page by page), so a hot lead can't be missed in a big batch.
  6. "Today" and "Last 7 days" move to the new day after midnight, even with the tab left open.
  - Tests: 33 agent (including a real-browser test), 14 backend and 16 browser tests pass. The new tests were also checked to **fail** without the fixes.

### 10 Dec 2026: why so few leads, and version 0.2.1
**What we found on the server** (read-only checks, 10 Dec):
- Leads were arriving, but very few: 41 in total (28 Prospects, 13 in the Review queue), and 0 from most runs.
- **Web search** asked the same 5 questions every 2 hours, so 62 of 67 results were "already checked". Brave and
  DuckDuckGo refused the server ("too many requests", CAPTCHA); the rest returned junk (google.co.in, a law university).
- **OpenStreetMap** found 0 every run: both tasks had no cities.
- **Wikidata** failed for the US with "500": the question took longer than Wikidata's 60-second limit.
- Map leads (Newark delis) had no contacts: the map only had their name and address, and they were small single shops.
- **The office PC is permanently banned by the main public OpenStreetMap server** (overpass-api.de), and the backup
  server (kumi) is broken. The server's own address still needs checking (DEPLOY.md, "Version 0.2.1 notes").
- The stress-test commits of 9 Dec were made after PR #1 was merged, so they were not on `main`; they ship with 0.2.1.

**Built in 0.2.1** (all free):
1. **Junk filter:** Google/Bing/Yahoo/Amazon sites in every country, schools, universities, government (.edu, .gov,
   .ac.uk…), news, jobs, review and register sites, dictionaries and recipe pages are left out of search results.
2. **More search engines:** Startpage, Qwant, Yahoo, Mojeek (was never really on) and Bing, plus Brave and DuckDuckGo.
   Searches are 7 s apart (was 3 s), and an engine that blocks is rested for 1–6 hours.
3. **Rotating searches:** each task now has a long list of searches (other product names such as soluble coffee and
   3-in-1 coffee mix, more buyer words, cities, result pages 2 and 3). The Australia task went from 5 searches to 106
   (about 9 runs, or 18 hours at every 2 h, before it starts again). Each run asks the next 12 and remembers where it stopped.
4. **"Why" in Runs:** each run shows notes, what was sent (new, in Review, merged…) and why companies were dropped
   (already checked, not a company site, website could not be read, product not on their site, competitor…).
   The database gets one new column, added by itself at start-up.
5. **Version on the page:** "Agent online · v0.2.1".
6. **Wikidata fixed:** a lighter question (fixed food, drink and grocery industries): the US answers in about 2 s
   instead of failing. Non-food wholesalers (clothing, electronics) are no longer included. A busy country is retried
   once and then shown as a short message.
7. **Contacts for map shops:**
   - A shop with no website, phone or email gets **one web search** for its name and city. A result is used only when
     its web address carries the shop's own name. Up to 20 a run; the rest wait for the next run.
   - A **chain store** gets the chain's head-office website from Wikidata, and the lead is named after the chain.
   - Facebook/Instagram links from the map are shown on the lead.
   - The map now asks for **chain supermarkets only**, unless the task asks for "retailer". Single shops are labelled
     "retailer", not "retail chain".
   - A server ban or error from the map servers is now reported in Runs, instead of showing "ok, 0".
- A code review found 7 problems (failed look-ups remembered for 30 days, look-up limit 0, search position moving past failed searches, junk filter too broad, single-shop operator treated as a chain, oversized run report stopping the loop, broken social links). All fixed, with tests.
- Tests: 112 agent (59 new), 19 backend (4 new), 27 browser (1 new). All pass.
- Live check from the office PC: Wikidata US gave 273 companies (was "500"). The map could not be checked here (ban).

---

### 17 Dec 2026: version 0.3.0 (branch `leads-v0.3-contacts-sources`)
**Better contacts (Priority 1 items 1–5 below):**
- Each email gets a department: Purchasing (purchase@, procurement@, import@, einkauf@…), Management (md@, ceo@…),
  Sales, General (info@…). Named people are read with their job title in several languages, without AI.
- An email or phone is linked to a person only when it is printed in their own card on the page.
- Contacts are sent purchasing first. A named MD/GM without their own email is still kept, so sales can ask for them.
- Reads Leadership, Board, Directors, Impressum and purchasing-department pages too.
- Leads page: department tags, filters "Has purchasing contact" and "Has MD/GM name", +5 score for a purchasing contact.
- Item 6 (guessing personal emails) was **not** built: guessed emails bounce.

**Official lists and PDFs:**
- Split per company even when the PDF lost its blank lines. The list owner's contacts (embassy email, a phone printed
  on every page) are left out.
- With AI on, the AI says which lines belong to which company (line numbers and the name only). Its answer is checked;
  contacts are always read by rules. With AI off (the server default) the improved rules do it.

**New source: news and buy-request feeds** (RSS / Atom: buy-lead sites, tender portals and news sites with a feed). Google Alerts feeds can't be used: google.com/robots.txt closes `/alerts/` to programs, and the agent follows robots.txt.
Only items that mention a wanted product and ask to buy, or are tenders, become leads.

**Fixes:** no lost leads in long website outages; one refused lead no longer blocks a batch; malformed website
addresses no longer crash a company; pop-ups for buy requests from known companies and for approvals from Review;
Windows batch pop-ups sound again; Android pop-ups (service worker); duplicate check ~5× faster (179 → 33 ms per lead
at 20,000 companies); search ignores accents and Turkish İ/ı (K4); CSV date really UTC.

**Still open:** the browser-fallback findings from the 0.2 review (it stays off on the server); trade-fair and
tender readers for sites without feeds; UN Comtrade.

**Tests:** 137 agent, 30 backend, 28 browser. All pass.

**Review fixes (same day, before deploy).** A code review of the branch found these, all fixed with tests:
- People: headings, places and products ("Sales Office: New York", "Premium Basmati Rice") were read as people; now a
  real job title is needed. Emails go to a person only when built from whole parts of their name (Mark no longer
  gets marketing@), and shared mailboxes (quality@, hr@ …) never go to one person.
- Lists: a description line ("General Trading of rice and spices") no longer takes a company's contacts; address
  numbers are not a phone; the first company after an embassy header is kept; with AI splitting, the contact lines
  under a name-only answer stay with that company.
- Feeds: the item's own page is the evidence link (not its comments feed); relative links work; "Tender coconut
  water" is not a tender. Google Alerts can't be used (google.com/robots.txt), so the form no longer suggests it.
- Alerts: a lead saved late in a slow batch is no longer missed (the check reads 2 minutes back); the alert index is
  added to existing databases; turning alerts off and on doesn't pop up the backlog.
- Outbox: a lead that keeps making the website fail (5xx) is set aside after 20 rounds instead of blocking all.
- Leads page: new look (tab counts, filter chips, status pills, phone cards); a guessed info@ is listed last.

### 21 Dec 2026: version 0.4.0, free AI models with automatic switching (branch `leads-v0.4-free-ai-models`)
- The agent can use several AI models in order: free hosted Gemini, Groq, Mistral and OpenRouter, then the local
  Ollama. Each is on when its key is set in `.env` (DEPLOY.md, "Free AI models"). No server memory needed.
- A model at its limit (429) is rested (1 min, doubling; 1 h for a daily quota; or as long as the service says) and
  the next one answers. A wrong key or model name rests it 6 h and says so in the log and Runs. 3 failures or
  unusable answers in a row rest it 2 min (doubling). Each model is kept under its own requests-per-minute.
- If no model can answer, the rules are used, as with the AI off.
- Runs page: one line per run says which models answered, which were at their limit, and how often rules were used.
- Default model names (changeable in `.env`): `gemini-flash-latest`, `openai/gpt-oss-20b` (Groq),
  `mistral-small-latest`, `meta-llama/llama-3.3-70b-instruct:free` (OpenRouter). Free lists change often; check them
  when signing up.
- Qwen and Chinese models added the same day: Qwen on Groq; Zhipu GLM Flash (free); Alibaba Model Studio Qwen (free
  quota for new accounts, then paid); SiliconFlow Qwen (free on the China site); free Qwen and GLM on OpenRouter; several
  local Qwen models in Ollama. A service can have several models, tried in order: a busy model passes to the next one;
  a used-up daily quota or a wrong key rests the whole service.
- Tests: 18 new (179 agent tests pass).

**Trade fairs and LinkedIn (same day):**
- New source **Trade fair exhibitors** with a choice of fairs per task: **Anuga** and **ISM** (Koelnmesse, Cologne; ISM
  2027 is 31 Jan – 3 Feb) and **SIAL Paris** (2026 exhibitors). Checked first: robots.txt of all three allows it.
  - Anuga / ISM: the catalogue's own keyword search, once per product name and once per buyer word (importer,
    distributor, wholesale). Other countries are left out from the list itself; each exhibitor page gives email,
    phone, website, address, distribution channels.
  - SIAL: its sitemaps (its search pages are closed by robots.txt). Product names that match the task lead to their
    exhibitor (matched by address, so most product pages are never opened: wafers 143 → 35 exhibitors), plus
    exhibitors with import/distribution/trading in their name. Exhibitor page gives website, address, activity
    fields; contacts come from the company's own website.
  - 60 pages per run (`AGENT_FAIR_PAGES_PER_RUN`), 5 s apart; pages kept 30 days, failed ones retried after a day,
    so each run reads new exhibitors. Runs page says what matched, what was kept and what waits for the next run.
  - Leads: "Exhibitor at Anuga 2025 (Cologne) · Hall … · …" and +5 "trade fair exhibitor: Anuga". Most exhibitors
    are manufacturers: left out as competitors unless the task asks for brands or manufacturers.
  - Live check (21 Dec): ISM + SIAL wafers for UAE and Anuga instant coffee for India read correctly; one real lead
    with 2 emails, 2 phones and website.
  - **Gulfood not built:** its 2027 exhibitor list (exhibitors.gulfood.com) shows "No Records Found" and its page
    loader fails with a server error, so there is nothing to read yet. Retry when the list works (before the fair),
    or use its exhibitor PDF in a Directory pages task.
- **Find on LinkedIn** on every lead: LinkedIn people-search links (Purchasing, Import, MD/GM, Key account, everyone)
  and the company page, opened in the salesperson's own browser and account. The agent never opens LinkedIn (its
  terms forbid automated access; linkedin.com stays on the block list).
- Tests: 8 new agent, 3 new backend, 2 new browser. All pass: 187 agent, 36 backend, 32 browser.

## 4. How the agent works today (short)

- **Runs all the time.** Every 60 seconds it checks whether any search task is due.
- **Task timing.** Each task runs on its own schedule (default every 24 hours), or at once with **Run now**.
- **Run size.** One run processes up to "Max companies per run" (default 30, max 200). Companies already checked are skipped for 30 days.
- **When leads appear.** Each lead is sent to the website **as soon as it's checked**, during the run (since 9 Dec 2026). The page shows it within 1 minute. With alerts on, hot leads also pop up on the computer within 30 seconds.
- **Where websites come from.** The agent has no fixed website list. It finds websites through the sources ticked in each task.
- **Rough yield.** A one-country, one-product task gives about **100–200 companies on the first run**, then only a few new ones a day. To get more, add more cities, products, countries and languages.

---

## 5. What we will do next (to-do list)

### Now: deploy 0.2.1 (10 Dec 2026)
- [ ] Merge PR #2 (0.2.1), then on the server: backup, `git pull`, `docker compose up -d --build`, `docker compose restart searxng` (DEPLOY.md).
- [ ] Check the badge says **v0.2.1**.
- [ ] Check whether the server is banned by overpass-api.de (DEPLOY.md, "Version 0.2.1 notes").
- [ ] Add **cities** to every task (one per line), e.g. Lagos, Abuja, Kano, Port Harcourt; Sydney, Melbourne, Brisbane, Perth, Adelaide.
- [ ] Untick Wikidata in coffee tasks if it keeps giving 0 leads (it only lists big companies).
- [ ] Clear the 13 leads waiting in the Review queue.
- [ ] After 2–3 runs, open **Runs** and read the "why" lines to decide the next step.

### Priority 1: better contacts (discussed 9 Dec 2026, not yet approved)
Goal: find **Purchasing / Procurement** department contacts, and **Managing Director / General Manager / Key Account Manager** names, emails and phones.

| # | Work | Expected result |
|---|---|---|
| 1 | Label each email by department: `purchase@`, `procurement@`, `import@` → Purchasing; `md@`, `ceo@`, `director@` → Management; `sales@`, `info@` → General. Show purchasing contacts first | Medium chance per company |
| 2 | Keep **every** person's name with their job title (MD, GM, Purchase Manager, Procurement Head…), in several languages, without needing AI. Today at most one name is kept | MD/GM names: medium–good |
| 3 | Read more pages: Management, Leadership, Board, Impressum (legal page), "Contact – Departments" | More names and department emails |
| 4 | Link a person to the email and phone shown next to their name | Named contacts with email/phone |
| 5 | New filters on the Leads page: "Has purchasing contact", "Has MD/GM name" | Faster for sales |
| 6 | *Optional:* guess personal emails from names (`firstname.lastname@company.com`), marked **Guessed** | Risky: guessed emails can bounce. Off by default |

**Limit:** free websites rarely publish personal emails or direct phone numbers, especially for Key Account Managers. Paid tools (section 6) are the main way to get these.

### Next alert options (discussed 9 Dec 2026, not built)
- [ ] Instant live push to the page (Server-Sent Events) instead of checking every 30–60 s.
- [ ] Email alert to the sales team for hot leads (free, using the website's mail setup).
- [ ] Telegram alert (free) or WhatsApp alert (paid: WhatsApp Business API, per message).
- [ ] Run active-demand tasks every 1–2 hours, and check RSS/buy-lead feeds every 15–30 minutes.

### Testing
- [ ] Work through [E2E_TEST_PLAN.md](E2E_TEST_PLAN.md): 52 tests in 3 priorities, with instant-coffee test data (Agglomerated and Spray-Dried) for AE, SA, GB, DE, NG, EG, AU, MA, TR, MX, CL.
- [x] **Priority-1 tests run** (9 Dec 2026): 17 of 24 pass, 2 pass but need the server check, 3 fail, 2 are server-only checks. New automated coffee tests: `frontend/e2e/p1-coffee.spec.ts` (10 Playwright tests) and `test_p1_…` in the agent tests.
- [x] **Fixed K1, K2, K3, K5, K6** (9 Dec 2026). K4 (Turkish "İ" search, minor) is still open. **K7:** retest the real coffee search (P1-09) on the server with web search on. On the test PC it found 0 instant-coffee buyers: Wikidata only lists big food companies, and both public OpenStreetMap servers were down. The problems the P1 run found were (details in E2E_TEST_PLAN.md section 5):
  - **K1/K2: coffee product names unknown.** A real Australia run gave **0 leads** with "Spray-Dried Instant Coffee", and 5 with extra spellings.
  - **K3: Cities box** splits "Dubai, UAE" into two places.
  - **K5: OpenStreetMap** fails for all cities when one server sends an error page.
  - **K6: buyer types** not strictly applied. The real run kept a brand, a manufacturer, a café and a pie cart.
  - **K4 (minor): search** for the Turkish "İ" doesn't work on the local test database.

### Priority 2: rest of the plan (architecture section 20)
- [ ] **Deploy and check on the production server.** Make sure the agent heartbeat shows "online".
- [ ] **Merge into the main kjsindia.com website** ([backend/INTEGRATION.md](backend/INTEGRATION.md)).
- [ ] **Run the sales team's first 3–5 real searches** as tasks and measure the results.
- [ ] **Fill the Block list** with existing customers and competitors.
- [ ] **Active demand sources:** news / Google Alerts RSS ("looking for wafer supplier"), public buy-lead pages.
- [ ] **Tenders:** UNGM, WFP, EU TED.
- [x] **Trade fair exhibitor readers:** Anuga, ISM, SIAL Paris (21 Dec 2026).
- [ ] **More fairs:** Gulfood (its list is broken on its site for now), Aahar, Fancy Food, Saudi Food Show.
- [ ] **Pre-fair alert:** matching exhibitors about 4 weeks before a fair, so sales can book meetings.
- [ ] **UN Comtrade:** suggest the top importing countries for each product (HS 1905, 1806, 1704, 2101, 1901).
- [ ] **Deep email check (Reacher):** needs outbound port 25, which shared hosting often blocks.
- [x] **Read websites built with JavaScript** (Playwright). Done 9 Dec 2026.
- [ ] **Switch on the browser on the server** once memory allows (`free -h` shows at least 2 GB available).
- [ ] **AI-drafted first messages** for sales to edit and send.
- [ ] **Weekly digest email** to the sales team.
- [ ] **"Similar companies"** and **"competitor customers"** search.
- [ ] **Unit 2 buyer list ready for the March 2027 launch.**

### Open questions
- Is a second server (just for the agent) approved later, or will it stay on `kjs-prod`?
- Sales team size, regions, and rules for assigning leads.
- List of existing customers and competitors for the block list.
- Priority countries and languages.
- Bot info page on kjsindia.com (`/bot`), which the agent names in its User-Agent.

---

## 6. Paid tools to consider later

Ordered roughly by value for KJS. **Prices are rough and change often. Check the vendor's current pricing before buying.**

### A. Find decision-makers (names, emails, phones of MD / GM / Purchase managers)
| Tool | What it gives | Rough price | Notes |
|---|---|---|---|
| **Apollo.io** | Very large B2B contact database, job titles, emails, some phones; API | Free tier; paid from about **$50–100 / user / month** | Best value to start. Search "Procurement Manager, food importer, UAE". Has an API for the agent |
| **Hunter.io** | Finds and checks emails for a company domain; email pattern guesser | Free 25 searches/month; paid from about **$35–50 / month** | Easy to add to the agent: give it a domain, get named emails |
| **Snov.io** | Similar to Hunter, plus email checking | From about **$30–40 / month** | Cheaper alternative |
| **Lusha** | Direct phone numbers and emails | From about **$30–50 / user / month** | Good for mobile numbers |
| **LinkedIn Sales Navigator** | Search people by title, company and country; message them | About **$100 / user / month** | Manual use by sales only. **The agent must not scrape LinkedIn** (against its terms) |
| **ZoomInfo** | Largest contact database | **Several thousand $ / year** | Expensive. Only if the volume justifies it |

### B. Find real importers (who actually imports coffee, biscuits, chocolate)
| Tool | What it gives | Rough price | Notes |
|---|---|---|---|
| **Volza / ImportGenius / Panjiva (S&P)** | Customs shipment records: who imported which product, from where, how much | About **$1,000–5,000+ / year** | **Strongest buyer signal.** Shows importers already buying these products. Volza covers many countries and Indian export data |
| **Kompass** | Company directory by industry and country, with contacts | Pay per list or subscription | Good for distributors and wholesalers |
| **TradeIndia / ExportersIndia / IndiaMART paid plans** | Buy leads from buyers posting needs | About **₹10,000–60,000 / year** | Active demand leads. Quality varies |
| **Tradekey / go4WorldBusiness / EC21 premium** | International buy leads | About **$300–1,500 / year** | Active demand from abroad |

### C. Better search and maps (more companies found per run)
| Tool | What it gives | Rough price | Notes |
|---|---|---|---|
| **Own Overpass server or a paid Overpass service** | OpenStreetMap search that can't be banned | Own server: free software, but needs a large disk and memory (not on `kjs-prod`). Paid services: check current prices | Needed if the public server bans `kjs-prod` too (it banned the office PC, Dec 2026) |
| **Google Places API** | Businesses by city and type, with website and phone | Pay per use (Google gives monthly free credit) | Much more complete than OpenStreetMap in many countries |
| **Brave Search API / SerpAPI / Serper.dev** | Reliable web search results | About **$5–50 / month** at our volume | Replaces free SearXNG when free engines start limiting it |

### D. Email checking (fewer bounces)
| Tool | What it gives | Rough price | Notes |
|---|---|---|---|
| **ZeroBounce / NeverBounce / MillionVerifier** | Confirms whether a mailbox exists | About **$5–10 per 1,000 checks** (cheaper in bulk) | Alternative to Reacher if the server can't use port 25 |

### E. Faster and smarter AI
| Option | What it gives | Rough price | Notes |
|---|---|---|---|
| **Bigger server or separate agent VPS** (8 vCPU / 32 GB) | Run a larger AI model (`qwen2.5:7b`) and more work at once | About **$20–60 / month** (Hostinger/Hetzner range) | Keeps everything free and open-source otherwise |
| **Claude API (Anthropic)** | Much better reading of names, job titles, products and buyer type; drafts first messages | Pay per use. Small models cost a few dollars per thousand pages | Only for pages the agent already fetched. Contacts still come from the website, never invented by AI |

### Suggested upgrade path
1. **Start (low cost):** Hunter.io or Apollo.io free/starter plan → add "find named contacts for this domain" to the agent (Priority 1 above).
2. **Next:** one import-data tool (Volza or ImportGenius) for the top 3–5 target countries → the best list of real importers.
3. **When volume grows:** Google Places API or a paid search API, and an email checker.
4. **Later:** a separate agent server or the Claude API for better AI reading.

---

## 7. Change log

| Date | Change |
|---|---|
| 1 Dec 2026 | First prototype (reference only, replaced) |
| 3 Dec 2026 | Architecture written; version 0.1 built (agent, backend, frontend) |
| 4–7 Dec 2026 | Reworked for the `kjs-prod` server; deployment guide, backups; code pushed to GitHub |
| 17 Dec 2026 | Version 0.3.0: better contacts (departments, named people, purchasing first), official lists/PDFs split per company, news and buy-request feeds, fixes (outbox, alerts, Android, duplicate speed, search, CSV time, malformed port) |
| 10 Dec 2026 | PR #2 opened for 0.2.1 |
| 10 Dec 2026 | Version 0.2.1: junk filter, more search engines, rotating searches, "why" in Runs, version badge, Wikidata fix, contacts for map shops; map ban detection; stress-test commits brought onto the branch |
| 10 Dec 2026 | Server checked: leads arriving but few (same searches, blocked engines, no cities, Wikidata 500); office PC banned by overpass-api.de |
| 9 Dec 2026 | Server stress test added (`deploy/stress.sh`): separate throwaway copy with its own database, 20k Agglomerated/Spray-Dried Instant Coffee leads across ~90 countries, same CPU/memory limits as the real Leads; also times kjsindia.com during the test. Results to be recorded here |
| 9 Dec 2026 | All of the above pushed to branch `leads-v0.2-live-alerts-coffee`; PR #1 opened for deployment (browser fallback stays off; 15 code-review findings and the slow duplicate check are still open) |
| 9 Dec 2026 | Fixed K1/K2 (coffee vocabulary, 6 languages), K3 (one city per line), K5 (OpenStreetMap error pages), K6 (unrequested buyer types → Review queue) |
| 9 Dec 2026 | Priority-1 tests run with Playwright and coffee data (10 new browser tests, 19 agent test cases) plus a real Australia search; found K3–K6 |
| 9 Dec 2026 | E2E test plan written (3 priorities, instant-coffee data in 11 countries); product-vocabulary gap K1/K2 found |
| 9 Dec 2026 | Fixed 6 code-review problems (browser crash, WebSocket security, file size limits, slow-website hold-up, missed alerts, midnight date filter) |
| 9 Dec 2026 | Leads sent one by one as soon as found; browser pop-up alerts for hot leads |
| 9 Dec 2026 | Playwright browser fallback for JavaScript websites (off on the server by default) |
| 9 Dec 2026 | Auto-refresh of lead lists; "Date found" filter and column; this status file created; contact-roles plan and paid-tools list added |
