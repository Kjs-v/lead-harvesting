# KJS Lead Agent: End-to-End Test Plan

**Created:** 9 Dec 2026 · **P1 run:** 9 Dec 2026 · **Updated:** 22 Dec 2026 (versions 0.4 and 0.5: free AI models, LinkedIn, fair readers, Send to portal, fair contacts, Start from a fair: P1-25 to P1-40, P2-18 to P2-33, P3-12 to P3-18) · **Main test products:** Agglomerated Instant Coffee, Spray-Dried Instant Coffee (Unit 1)

This plan lists every test needed before and after go-live, grouped into **3 priorities**:

| Priority | Meaning | When |
|---|---|---|
| **P1: Must pass** | Without these, the system gives wrong leads, loses leads or is unsafe | Before going live on the server |
| **P2: Should pass** | Important features and quality; a failure here makes the tool less useful | Within the first 2 weeks of use |
| **P3: Nice to pass** | Edge cases, performance, long-term operation | Before scaling up (more tasks, AI, browser) |

**Columns:**
- **How:** `Auto` = covered by an automated test (named), `Auto (to add)` = should be automated, `Manual` = a person checks it.
- **Status:** ✅ passing · ⏳ not run yet · ❌ known failing.

**Automated suites** (last run 22 Dec 2026):

| Suite | Result |
|---|---|
| Agent | 187 pass |
| Backend | 51 pass |
| Browser (Playwright) | 35 pass |
| Portal side (kjs-global-site `backend/tests/test_lead_agent.py`) | 14 pass |

The **P1 coffee tests** are in `frontend/e2e/p1-coffee.spec.ts` (data in `frontend/e2e/coffee-data.ts`) and in `agent/tests/test_agent.py` (`test_p1_…`).
```bash
cd agent   && ..\.venv\Scripts\python -m pytest -q
cd backend && ..\.venv\Scripts\python -m pytest -q
cd frontend && npm run test:e2e                          # everything
cd frontend && npx playwright test e2e/p1-coffee.spec.ts # only the P1 coffee tests
```

The portal side of Send to portal is tested in the kjs-global-site repo (needs its test database):
```bash
cd kjs-global-site/backend && .venv/Scripts/python.exe -m pytest -q tests/test_lead_agent.py
```

---

## 1. Test data

### 1.1 Real search tasks: instant coffee in different countries

Create these on the **Search tasks** page (on the test PC first, then on the server). Each task is kept small (1–2 countries) so results can be checked by hand.

| Task ID | Name | Products | Countries | Cities (map search) | Languages | Buyer types |
|---|---|---|---|---|---|---|
| **C1** | Agglomerated Coffee – UAE & Saudi | Agglomerated Instant Coffee | AE, SA | Dubai, UAE · Riyadh, Saudi Arabia · Jeddah, Saudi Arabia | en, ar | importer, distributor, wholesaler, retail chain |
| **C2** | Agglomerated Coffee – UK & Germany | Agglomerated Instant Coffee | GB, DE | London, UK · Hamburg, Germany | en, de | importer, distributor, wholesaler, brand |
| **C3** | Agglomerated Coffee – Nigeria & Egypt | Agglomerated Instant Coffee | NG, EG | Lagos, Nigeria · Cairo, Egypt | en, ar | importer, distributor, wholesaler |
| **C4** | Spray-Dried Coffee – Australia | Spray-Dried Instant Coffee | AU | Sydney, Australia · Melbourne, Australia | en | importer, distributor, retail chain, brand |
| **C5** | Spray-Dried Coffee – Morocco & Turkey | Spray-Dried Instant Coffee | MA, TR | Casablanca, Morocco · Istanbul, Turkey | fr, ar, tr | importer, distributor, wholesaler |
| **C6** | Spray-Dried Coffee – Mexico & Chile | Spray-Dried Instant Coffee | MX, CL | Mexico City, Mexico · Santiago, Chile | es | importer, distributor, wholesaler |

Settings for all six:
- **Sources:** OpenStreetMap, Wikidata and Web search all on.
- **Schedule:** run every 24 hours.
- **Max companies per run:** 50.
- **Review below score:** 40.
- **Leads without contact:** "Keep all".

**Alternative spellings to test (see test P1-08):**

| Language | Instant coffee | Spray-dried | Agglomerated |
|---|---|---|---|
| English | instant coffee, soluble coffee | spray dried, spray-dried | agglomerated, granulated |
| French | café soluble, café instantané | séché par atomisation | aggloméré |
| Spanish | café soluble, café instantáneo | secado por aspersión / atomización | aglomerado |
| German | löslicher Kaffee, Instantkaffee | sprühgetrocknet | agglomeriert |
| Turkish | hazır kahve, çözünebilir kahve | sprey kurutulmuş | aglomere |
| Arabic | قهوة سريعة الذوبان، قهوة فورية | مجففة بالرذاذ | — |

### 1.2 Fake leads for automated tests

Used by automated tests only. They use made-up `.example` websites and are **never contacted**. Phone numbers have a valid format for their country but are fictional.

| Key | Company | Country | Kind | Product text on its "website" | Expected result |
|---|---|---|---|---|---|
| `t:ae1` | Gulf Soluble Coffee Trading LLC | AE | Prospect | "Importer of agglomerated instant coffee", email `buying@gulfsoluble.example` | Prospect, unit1, score ≥ 70 |
| `t:sa1` | Riyadh Coffee Distribution Co. | SA | Prospect | Arabic page: "موزع قهوة سريعة الذوبان" | Prospect, unit1 (Arabic match) |
| `t:gb1` | Thames Beverage Imports Ltd | GB | Prospect | "Spray dried instant coffee wholesaler" (no hyphen) | Prospect for C4/C5/C6 products |
| `t:de1` | Hamburg Kaffee Import GmbH | DE | Prospect | "Großhandel für löslichen Kaffee" | Prospect, wholesaler (German) |
| `t:ng1` | Lagos Instant Coffee Buyers | NG | **Active demand** | "We are looking for supplier of agglomerated instant coffee, 2 containers monthly" | Active demand + **pop-up alert** |
| `t:eg1` | Cairo Food Stuff Co. | EG | Needs contact | Mentions instant coffee, **no email or phone** | Needs contact list, guessed `info@` |
| `t:ma1` | Casablanca Distribution Café | MA | Prospect | "Distributeur de café soluble" | Prospect (French) |
| `t:tr1` | İstanbul Hazır Kahve İthalat | TR | Prospect | "Hazır kahve ithalatçısı" | Prospect (Turkish) |
| `t:mx1` | Distribuidora Café México SA | MX | Prospect | "Distribuidor de café soluble secado por aspersión" | Prospect (Spanish) |
| `t:au1` | Sydney Coffee Traders (JavaScript site) | AU | Prospect | Contacts appear **only after JavaScript** runs | Found only with the browser fallback |
| `t:au2` | Melbourne Coffee Roasters | AU | — | "We **manufacture** instant coffee" (a competitor) | **Dropped** (manufacturer) |
| `t:dup` | Gulf Soluble Coffee Trading (2nd source) | AE | Prospect | Same domain as `t:ae1` | **Merged** into `t:ae1`, not a 2nd lead |

---

## 2. P1: Must pass (before go-live)

| ID | Area | Test | Expected result | How | Status |
|---|---|---|---|---|---|
| P1-01 | Login | Wrong token is refused; right token opens Leads; Sign out works | Message on wrong token; Leads page opens | Auto: `login` e2e tests | ✅ |
| P1-02 | Agent link | Agent heartbeat reaches the website | "Agent online" badge; offline after 15 min without heartbeat | Auto: `agent shows online…` + Manual on server | ✅ / ⏳ server |
| P1-03 | Security | Agent API refuses a wrong signature, an old timestamp and the admin token | 401 every time | Auto: `test_agent_signature_checks` | ✅ |
| P1-04 | Security | Agent never reads private or internal addresses (localhost, 10.x, 169.254.x, internal names), including after redirects | Blocked | Auto: `test_url_guard_blocks`, `test_fetcher_respects_robots_and_redirect_guard` | ✅ |
| P1-05 | Security | Browser fallback: no WebSockets, no file over 5 MB, page total 15 MB | Blocked; page still read | Auto: `test_real_browser_blocks_websockets_and_oversized_files` | ✅ |
| P1-06 | Tasks | Create tasks **C1–C6**; click **Run now** | Agent picks each up within 1 minute; run history shows each source | Auto: `P1-06 / P1-07` (Playwright, C1–C6 typed in the UI) | ✅ (K3 fixed: one city per line) |
| P1-07 | Tasks | A task is never run twice at the same time | Second claim returns nothing | Auto: `test_task_claim_once` + `P1-06 / P1-07` (6 coffee tasks each handed out once; Run now works) | ✅ |
| **P1-08** | **Product matching** | Tasks with "Agglomerated Instant Coffee" or "Spray-Dried Instant Coffee" must accept sites that say *instant coffee*, *soluble coffee*, *spray dried* (no hyphen), *café soluble*, *löslicher Kaffee*, *hazır kahve*, *قهوة سريعة الذوبان* (fake leads `t:ae1`–`t:mx1`) | Accepted as matching, unit = **unit1** | Auto: `test_p1_08_instant_coffee_pages_match` (16 cases, 8 countries × 2 products) | ✅ (K1/K2 fixed: 16 of 16 accepted, labelled correctly) |
| P1-09 | Results | Task **C4** (Australia) finds real companies | At least 20 companies on the first run; each has a website, country AU and evidence link | Manual: real run of C4 (OpenStreetMap + Wikidata; web search off on the test PC) | ❌ Rerun after fixes: still **0 leads**, but now for the right reasons. Wikidata's 34 Australian food companies don't mention instant coffee (the 5 earlier leads only said "coffee": Lavazza, a café, a pie cart). Both public OpenStreetMap servers were down, now reported clearly per city (K5 fix). Web search is off on the test PC. **Retest on the server with web search on (K7).** |
| P1-10 | Results | Leads from **C1–C6** are in the right country | Spot-check 10 per task: country correct in ≥ 9 | Auto: `P1-10` (country filter) + real run C4 | ✅ filter; real run: 5 of 5 leads in AU |
| P1-11 | Contacts | Emails (including "name [at] domain" and Cloudflare-hidden), phones in each country's format, WhatsApp links | Extracted; fake and placeholder emails dropped | Auto: `test_extract_contacts`, `test_placeholder_emails_dropped`, `test_fake_demo_numbers_dropped` | ✅ |
| P1-12 | Contacts | Phone numbers for AE, SA, GB, DE, NG, EG, MA, TR, MX, AU are stored in +country format | e.g. `+971…`, `+966…`, `+49…`, `+52…` | Auto: `P1-12` (Playwright: AE, SA, GB, DE, NG, MA, TR, MX numbers typed locally → +country) | ✅ |
| P1-13 | Lists | Each lead lands in the right list: Active demand / Prospects / Needs contact | `t:ng1` → Active demand; `t:eg1` → Needs contact; others → Prospects | Auto: `P1-13` (Playwright, coffee data) + `each list holds the right leads` | ✅ |
| P1-14 | Competitors | A manufacturer of instant coffee is dropped when the task doesn't want manufacturers (`t:au2`) | No lead | Auto: `test_p1_14_instant_coffee_manufacturer_is_dropped` | ✅ (with "brand" ticked, a manufacturer now goes to Review: K6) |
| P1-15 | Duplicates | Same domain from two sources (`t:dup`) | One lead, two evidence links | Auto: `P1-15` (Playwright: same website from OSM → merged, 2 evidence links) | ✅ |
| P1-16 | Block list | Customers and competitors on the Block list never appear | Lead skipped, also on later runs | Auto: `P1-16` (Playwright: blocked in UI → agent told to skip it, website refuses it) | ✅ |
| P1-17 | Live sending | Leads appear **during** a run, one by one | First lead on the page within ~2 min of Run now | Auto: `P1-17` (Playwright: open page shows a new lead within 1 minute) + `test_leads_are_sent_as_soon_as_ready…` | ✅ / ⏳ server |
| P1-18 | Live sending | Website down during a run | Leads wait in the agent outbox and arrive later; none lost | Auto: same test | ✅ |
| P1-19 | Alerts | "Turn on alerts" → a new Active demand lead (`t:ng1`) pops up; old leads don't | One pop-up "🔥 New buyer request" | Auto: `P1-19` (Playwright: coffee RFQ from Saudi pops up) | ✅ |
| P1-20 | Alerts | Hot lead inside a batch of 300 leads | Still pops up | Auto: `…when 300 other leads arrive…` | ✅ |
| P1-21 | Date filter | Today / Yesterday / Last 7 days / Choose dates, in India time | Correct leads shown; "Date found" column correct | Auto: `P1-21` (Playwright: Today / Yesterday / Choose dates) + `test_found_date_filter` | ✅ |
| P1-22 | Export | CSV export of filtered coffee leads opens in Excel; formula injection escaped | File downloads; `=HYPERLINK` shown as text | Auto: `P1-22` (Playwright: product filter → only coffee leads, Date found column, `=HYPERLINK` escaped) | ✅ |
| P1-23 | Deploy | Server deployment per DEPLOY.md: 5 containers running, main website untouched, HTTPS works on leads.kjsindia.com | All checks in DEPLOY.md step 7 pass | Manual | ⏳ |
| P1-24 | Deploy | Nightly backup runs, and a restore works | Backup file created; `restore.sh` restores to a test DB | Manual | ⏳ |
| P1-25 | Portal security | The portal refuses a call with no signature, the wrong secret, an old timestamp (over 5 minutes) or a changed body | 401 every time; nothing saved | Auto: portal `test_unsigned_wrong_and_old_calls_are_refused` | ✅ |
| P1-26 | Portal security | Portal without `LEAD_AGENT_SECRET` (or under 32 characters); `lead_agent` switched off in modules.ini | 503 "not set up" / 404 | Auto: portal `test_closed_without_a_secret_and_404_when_off` | ✅ |
| P1-27 | Portal security | A normal staff login (no signature) cannot post leads to the portal | 401 | Auto: portal `test_a_staff_login_is_not_enough` | ✅ |
| P1-28 | Send to portal | Send one lead: it becomes a buyer record marked "Lead agent", with the best contact (verified email first, WhatsApp phone first, purchasing person first) and score, fairs and reasons in the notes | Record in the portal; lead shows "Sent to portal" | Auto: `test_send_maps_the_best_contact_and_marks_it_sent` + portal `test_signed_call_saves_records_as_lead_agent` | ✅ |
| P1-29 | Send to portal | Send the same lead twice; send a buyer already imported from Excel or already an enquiry | Never a second record: "already sent", "already imported" or "already in the system" | Auto: portal `test_same_lead_twice_is_saved_once`, `test_buyer_already_imported_is_a_duplicate` + `test_duplicate_and_refused_answers` | ✅ |
| P1-30 | Send to portal | Try to send a lead in Review, an opted-out buyer, and a lead with only guessed contacts | Not sent; the reason is shown ("in review", "opted out", "no usable contact") | Auto: `test_only_leads_that_can_be_called_are_sent` | ✅ |
| P1-31 | Send to portal | Portal down while sending | Lead shows "Waiting"; retried (5 min, then longer); arrives when the portal is back; after 10 failed tries shows "Failed" | Auto: `test_portal_down_waits_and_is_tried_again`, `test_gives_up_after_the_last_try` | ✅ |
| P1-32 | Fair contacts | Import a CSV where one row has Consent "yes" and one "no" | Only the "yes" row becomes a lead, with the note "Consent to be contacted: given at …"; the "no" row is listed as skipped and never stored | Auto: `test_only_consenting_rows_become_leads` + e2e `a badge-scan CSV becomes leads…` | ✅ |
| P1-33 | Fair contacts | A buyer who opted out earlier is in the fair CSV with Consent "yes" | Skipped "opted out earlier"; not brought back | Auto: `test_an_opted_out_buyer_is_not_brought_back` | ✅ |
| P1-34 | Fair contacts | A sales user (not manager) tries to import | Refused (403) | Auto: `test_managers_only` | ✅ |
| P1-35 | Portal security | A lead id longer than 60 characters; a request over 1 MB sent in chunks (no size header) | Long id refused, never cut (two leads never merge); big request stopped at 1 MB | Auto: portal `test_a_long_key_is_refused_never_cut`, `test_a_big_body_without_content_length_is_stopped` | ✅ |
| P1-36 | Deploy | On the server: `docker network create kjs_leads`, both apps joined, same secret in both `.env` files. From outside the server, call `https://<portal>/api/v1/integrations/lead-agent/records` | Lead app reaches the portal; the outside call is refused by Nginx | Manual | ⏳ |
| P1-37 | Deploy | Portal migration 0075 on a copy of the production database (after relinking it to #188/#189, whichever merged last) | `alembic upgrade head` works; old records show source "import" | Manual | ⏳ |
| P1-38 | Real run | On the server: send 3 real leads from leads.kjsindia.com | They appear on the portal Leads page under "Lead agent" with the tag, and auto-assign gives them to a sales person | Manual | ⏳ |
| P1-39 | AI models | A wrong API key for a free AI service | That service rests; the next model answers; the key never appears in the logs | Auto: `test_wrong_key_or_model_rests_long_and_never_logs_the_key` | ✅ |
| P1-40 | LinkedIn | "Find on LinkedIn" on a lead | Opens a LinkedIn search in a new tab; the agent itself never calls LinkedIn | Auto: e2e `Find on LinkedIn opens LinkedIn searches…` | ✅ |
| P1-41 | Portal access | From KJS portal Admin > Lead harvesting: open lists, a lead, tasks, block list, reports | Same data as this website; each call signed as the person | Auto: portal `test_lead_harvest.py`, `test_v06_portal_users.py` + Manual on the portal | ✅ / ⏳ manual |
| P1-42 | Portal access | Portal person with harvest.view only: tries to add a note; with harvest.work but not manage: tries to add a search task | Note refused by the portal (403); task refused by this platform ("Managers only") | Auto: `test_view_only_cannot_change_anything`, `test_sales_cannot_do_manager_things_through_the_portal` | ✅ |
| P1-43 | Portal access | A forged, changed or old portal call (other user, other role, changed body or path) | 401, nothing changed | Auto: `test_a_forged_or_changed_portal_call_is_refused` (9 cases) | ✅ |

## 3. P2: Should pass (first 2 weeks)

| ID | Area | Test | Expected result | How | Status |
|---|---|---|---|---|---|
| P2-01 | Languages | Web search queries are built in the task's languages (en, ar, fr, de, tr, es) for **C1–C6** | Queries in each language listed in the run | Auto: `test_search_queries_multilingual` (to extend to coffee) | ✅ / ⏳ |
| P2-02 | Languages | Arabic, French, German, Turkish and Spanish coffee pages are matched (fake leads `t:sa1`, `t:de1`, `t:ma1`, `t:tr1`, `t:mx1`) | Correct buyer type and product | Auto (to add) | ✅ (K1 fixed: Arabic, French, German, Turkish, Spanish pages match) |
| P2-03 | Buyer type | Importer / distributor / wholesaler / supermarket words in each language set the buyer type | e.g. "ithalatçı" → importer | Auto: `test_classify_multilingual_and_boundaries` | ✅ |
| P2-04 | JavaScript sites | A site that shows contacts only through JavaScript (`t:au1`) | Contacts found by the browser fallback; at most 2 browser pages | Auto: `test_browser_fallback_reads_javascript_site` | ✅ |
| P2-05 | JavaScript sites | The browser is **not** used when the fast read already finds contacts | No browser pages opened | Auto: `test_browser_not_used_when…` | ✅ |
| P2-06 | JavaScript sites | Browser crash or missing Playwright | Agent keeps working; the browser turns off after 3 crashes | Auto: `test_browser_crash…`, `test_renderer_without_playwright…` | ✅ |
| P2-07 | Politeness | robots.txt respected; 5 seconds between pages of the same site; blocked sites (LinkedIn, Alibaba…) never opened | No disallowed fetches | Auto: `test_fetcher_respects_robots…` | ✅ |
| P2-08 | Review queue | Low-score leads and possible duplicates go to Review; Approve / Merge / Reject work | Correct list after each action | Auto: `test_low_score_goes_to_review…` + Manual UI | ✅ / ⏳ |
| P2-09 | Needs contact | A lead without contact is re-searched after 30 days and moves to Prospects when a contact is found | Moves automatically | Auto (to add) | ⏳ |
| P2-10 | Lead detail | Notes, status, follow-up date (India time), Good/Bad feedback, "wrong number" | Saved and shown correctly | Auto: `lead details` e2e tests | ✅ |
| P2-11 | Opt-out | Deleting a lead with "opt out" stops it from coming back | Never re-added | Auto: `test_blocklist_and_suppression` | ✅ |
| P2-12 | Reports | Leads per day, per source, per country for the coffee tasks | Numbers match the lists | Auto: `reports count the leads` + Manual | ✅ / ⏳ |
| P2-13 | Auto-refresh | A list left open shows new leads within 1 minute; keeps filters and page | Yes | Manual (to automate) | ⏳ |
| P2-14 | Slow website | A slow website doesn't slow down reading of companies | Run time unchanged | Auto: `test_slow_website_does_not_hold_up_workers` | ✅ |
| P2-15 | Sources | One source failing (e.g. Wikidata down) doesn't stop the others | Run report shows "failed" for that source only | Auto: `test_run_task_handles_failing_source…` | ✅ |
| P2-16 | Sources | OpenStreetMap with the cities from **C1–C6** returns businesses | Each city finds ≥ 1 business, or a clear "place not found" | Manual | ⏳ |
| P2-17 | Units | Coffee leads tagged **unit1**; Unit 1 filter shows them | Correct | Auto (to add) | ✅ (coffee leads tagged unit1) |
| P2-18 | AI models | The first free model hits its limit, runs out of daily quota, or the network fails | The next model answers; the busy one rests (longer each time it fails in a row) | Auto: `test_model_at_its_limit_is_rested…`, `test_rest_follows_retry_after…`, `test_network_failure_tries_the_next_model` | ✅ |
| P2-19 | AI models | Qwen and other Chinese services: only services with a key are turned on; a used-up quota rests the whole service, a wrong model name only that model | As described | Auto: `test_chinese_and_qwen_services`, `test_config_turns_on_only_services_with_a_key`, `test_used_up_quota_or_wrong_key_rests_the_whole_service`, `test_wrong_model_name_rests_only_that_model` | ✅ |
| P2-20 | AI models | All online models busy; old single-Ollama settings | Local Ollama answers last; old settings still work | Auto: `test_local_ollama_is_the_last_fallback…`, `test_old_single_ollama_setup_still_works` | ✅ |
| P2-21 | Fair readers | Task with Anuga and ISM ticked, product "wafers" | Exhibitors that sell or buy the product are kept, others dropped; each has its exhibitor page as evidence | Auto: `test_anuga_reads_product_and_buyer_searches…`, `test_koelnmesse_list_and_exhibitor_page` + Manual: one real run on the server | ✅ / ⏳ real run |
| P2-22 | Fair readers | Task with SIAL Paris ticked | Exhibitors found through the site maps | Auto: `test_sial_uses_sitemaps…`, `test_comexposium_exhibitor_page` | ✅ |
| P2-23 | Fair readers | One fair website down or changed | "Could not read <fair>" in the run report; the other fairs and sources still run | Auto: `test_unreadable_fair_says_so_and_other_fairs_still_run` | ✅ |
| P2-24 | Fair readers | A lead found as a fair exhibitor | "Exhibitor at <fair>" in Why this score; leads from other sources don't get it | Auto: `test_fair_exhibitor_gets_a_reason_on_the_lead`, `test_other_sources_get_no_fair_reason` | ✅ |
| P2-25 | Fair readers | Tick fairs on a task, save, open it again | Fairs still ticked; the agent receives them | Auto: e2e `trade fairs: tick fairs, save…` + `test_task_with_fairs_reaches_the_agent` | ✅ |
| P2-26 | Send to portal | Tick 5 rows, "Send to portal"; open one lead | Each row shows its portal tag; the lead page "KJS portal" section shows the status and "Send again" | Auto: e2e `ticked leads are queued for the portal…` + `test_state_for_many_leads` | ✅ |
| P2-27 | Send to portal | The portal refuses a lead (e.g. unknown category, no email or phone) | The lead shows the portal's own reason | Auto: `test_a_refused_call_waits_with_the_portals_message` + portal `test_refused_leads_say_why` | ✅ |
| P2-28 | Send to portal | Products map to the right portal category (coffee, wafers, biscuits, chocolate-bars…); change `config/lead_agent.ini` | Right category; the ini change works without a restart | Auto: portal `test_category_map_comes_from_the_ini` + Manual: sales check the map | ✅ / ⏳ sales check |
| P2-29 | Portal Leads page | "Lead agent" source filter; the status line | Only agent records, each with a "Lead agent" tag; status line only for people with `records.lead_agent` | Auto: portal `test_leads_page_lists_only_agent_records_with_their_tag`, `test_status_allowed_and_forbidden` | ✅ |
| P2-30 | Fair contacts | Import the same file twice; a file without a Company or Consent column | Second import adds nothing ("already imported"); the file without the column is refused with a clear message | Auto: `test_the_same_file_twice_adds_nothing`, `test_a_file_without_consent_or_company_column_is_refused` | ✅ |
| P2-31 | Fair contacts | An imported fair contact | +10 "met at a trade fair: <fair>" in Why this score | Auto: e2e `a badge-scan CSV becomes leads…` | ✅ |
| P2-32 | Start from a fair | New task, "Start from a fair" → Gulfood | Name, countries (AE, SA, OM…), languages and buyer types filled in; products untouched | Auto: e2e `starting a task from a fair fills in its markets…` + Manual: sales check the country list of each fair | ✅ / ⏳ sales check |
| P2-33 | Fair contacts | A real export from the badge-scanner app (e.g. Gulfood's) and a sheet of typed business cards | Columns recognised (Company, Name, Job title, Email, Phone, Country, Consent) | Manual | ⏳ |

## 4. P3: Nice to pass (before scaling up)

| ID | Area | Test | Expected result | How | Status |
|---|---|---|---|---|---|
| P3-01 | Memory | All six coffee tasks running on the server: agent stays under its memory limit (768 MB; 1280 MB with the browser) | `docker stats` within limits; main website unaffected | Manual | ⏳ |
| P3-02 | Volume | Max companies per run = 200 for one task | Run finishes; page stays fast | Manual | ⏳ |
| P3-03 | Recheck | Second run within 30 days skips companies already checked | Few or no new leads | Auto: part of `test_run_task_handles_failing_source…` | ✅ |
| P3-04 | Large pages | A page or PDF over the size limit is skipped | Skipped, no crash | Auto: `test_fetcher_size_limit` | ✅ |
| P3-05 | Busy APIs | OpenStreetMap / Wikidata / SearXNG return 429 or 503 | Retried with pauses, then reported | Auto: `test_api_retries_busy_server` | ✅ |
| P3-06 | AI on | With Ollama on, buyer type, products and people's names are refined; AI never adds emails or phones | Same or better results; no invented contacts | Manual (when AI is turned on) | ⏳ |
| P3-07 | Restart | Agent container restarts in the middle of a run | Leads already sent are kept; outbox resent; no duplicates | Manual | ⏳ |
| P3-08 | Midnight | Lists and alerts across midnight India time | Correct day | Auto: `'Today' moves to the new day…` | ✅ |
| P3-09 | Browser support | Leads pages in Chrome, Edge and Firefox; alerts allowed / blocked | Works; "Alerts blocked" shown when blocked | Manual | ⏳ |
| P3-10 | Storage blocked | Browser storage blocked | Page still works | Auto: `page does not go blank…` | ✅ |
| P3-11 | Long run | Agent runs 7 days with C1–C6 daily | No memory growth; heartbeat steady; backups present | Manual | ⏳ |
| P3-12 | AI models | Many requests in a short time | Requests spaced; extra ones go to the next model; no wait longer than the max wait | Auto: `test_requests_are_spaced_and_spill_over…`, `test_no_wait_longer_than_max_wait` | ✅ |
| P3-13 | Fair readers | A fair with more exhibitors than the page budget | Stops at the budget; the next run carries on where it stopped | Auto: `test_page_budget_stops_and_the_next_run_carries_on` | ✅ |
| P3-14 | Send to portal | More than 50 leads in one call | Portal refuses the call; the lead app sends in batches of 50 | Auto: portal `test_too_many_leads_in_one_call` | ✅ |
| P3-15 | Send to portal | Tick and send 200 leads | All arrive within a few minutes; both apps stay fast | Manual | ⏳ |
| P3-16 | Fair contacts | A 2000-row CSV (the limit) and a 2001-row CSV | First imports in under a minute; second refused with a clear message | Manual | ⏳ |
| P3-17 | Portal security | A correctly signed body that is not JSON | Clear 422 "The leads could not be read" | Auto: portal `test_a_signed_body_that_is_not_json_is_a_clear_422` | ✅ (found and fixed a 500 error) |
| P3-18 | Send to portal | Restart the lead backend while leads are "Waiting" | They are sent after the restart; no duplicates | Manual | ⏳ |

---

## 5. Known problems found while writing this plan

| # | Problem | Affects tests | Suggested fix |
|---|---|---|---|
| K1 ✅ fixed 9 Dec | **"Agglomerated Instant Coffee" and "Spray-Dried Instant Coffee" are not in the agent's product vocabulary.** Only the exact full phrase matches, so pages saying "instant coffee", "soluble coffee" or "café soluble" are **dropped** (web search and Wikidata results), and the unit stays empty | P1-08, P2-02, P2-17 | Add both as known products (unit1) with the spellings in section 1.1. Match the specific type where the page names it, and fall back to "instant coffee" words. **Until then:** in the task, write products as `Agglomerated Instant Coffee, Spray-Dried Instant Coffee, instant coffee, soluble coffee, café soluble` |
| K2 ✅ fixed 9 Dec | A product with a hyphen ("Spray-Dried") doesn't match the same words with a space ("spray dried") | P1-08 | Treat hyphens and spaces as the same when matching |
| K3 ✅ fixed 9 Dec | **The "Cities for map search" box splits on commas.** "Dubai, UAE" (the format its own example "Lagos, Nigeria" shows) becomes two places, "Dubai" and "UAE", so OpenStreetMap also searches a **whole country**: slow, broad, and likely to time out | P1-06 | Put one city per line (like the Directory URLs box), and keep "City, Country" together |
| K4 | Searching the leads list for "İstanbul" (Turkish dotted İ) finds nothing on the **local test database** (SQLite can't lower-case "İ"). Typing "istanbul" with a plain i doesn't find it on any database | P3 | Also search a simplified copy of the name (accents and dotted letters removed) |
| K5 ✅ fixed 9 Dec | **OpenStreetMap fails completely when a server sends an error page.** In the real run, the main server was busy (502) and the backup answered "200 OK" with an error page. The agent tried to read that as data, so the whole source failed for **all** cities | P1-09, P2-16 | Treat a non-data answer as a failure: try the other server, then skip only that city |
| K6 ✅ fixed 9 Dec | **Buyer types aren't strictly applied.** The real C4 run kept a coffee brand (Lavazza), a manufacturer (Asahi, kept because "brand" was ticked), a café (horeca) and a pie cart labelled "wholesaler", although the task asked for importers, distributors, retail chains and brands | P1-09 | Drop or send to Review leads whose buyer type isn't one the task asked for; treat big coffee brands as possible competitors |

---

| K7 | **Few instant-coffee buyers reach the agent without web search.** In the real Australia run, Wikidata only lists big food companies, and the public OpenStreetMap servers were down. Web search (SearXNG) is the main source for "instant coffee importer Australia" style queries, and it's off on the test PC | P1-09 | Retest P1-09 on the server, where web search is on. Add directory pages (importer lists, Gulfood/SIAL exhibitor lists) to the coffee tasks. Later, a paid search API (PROJECT_STATUS.md section 6) |

### How they were fixed (9 Dec 2026)
- **K1/K2:** the agent now knows "instant coffee", "agglomerated instant coffee" and "spray-dried instant coffee" in 6 languages.
  - A page that names the type is labelled with it. A page that only says "instant coffee" still matches, but is labelled "instant coffee".
  - Hyphens and spaces are treated the same.
  - A typed name that contains a known product uses that product's words, so "Instant Coffee Powder" uses "instant coffee". A coffee shop still doesn't match.
- **K3:** the Cities box takes **one city per line**, so "Dubai, UAE" stays one place.
- **K5:** OpenStreetMap treats an error page as a failure, tries the other server, and skips only the city that failed. The test replays the real outage, and it failed on the old code with the same error.
- **K6:** a prospect whose buyer type the task didn't ask for, or whose type is unknown, goes to the **Review queue**, with the reason under "Why this score". Buyer requests (Active demand) are never held back.

## 6. Sign-off

| Priority | Passed | Total | Signed off by | Date |
|---|---|---|---|---|
| P1 | 19 (+2 automated part passes, server check pending) · ❌ 1 (P1-09, needs web search: K7) · ⏳ 2 server-only · **0.4–0.5:** 13 ✅, 3 ⏳ (P1-36 to P1-38 on the server) | 40 | | |
| P2 | 9 (+3 partly) · **0.4–0.5:** 12 ✅ (+3 partly), 1 ⏳ | 33 | | |
| P3 | 5 · **0.4–0.5:** 4 ✅, 3 ⏳ | 18 | | |

*Update the Status column and this table after every test round.*
