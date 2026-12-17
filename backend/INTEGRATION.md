# Merging the Leads module into the main KJS website

The module is self-contained: copy three folders and change **one function** for login.

## 1. Backend (FastAPI)

1. Copy `backend/app/leads/` into the main backend, e.g. `app/leads/`.
2. Add any missing packages from `backend/requirements.txt` (`phonenumbers`, `rapidfuzz`; the rest are usually present).
3. **Use the site's database session.** Where the app creates its `sessionmaker`:
   ```python
   from app.leads import include_leads
   from app.leads.db import configure as configure_leads_db

   configure_leads_db(SessionLocal)   # the site's existing sessionmaker (same PostgreSQL)
   include_leads(app)                 # adds /api/leads/* and /internal/agent/*
   ```
4. **Use the site's login.** Edit only `app/leads/auth.py` → `require_staff`:
   ```python
   def require_staff(user = Depends(get_current_user)) -> StaffUser:   # the site's own dependency
       if not user or not user.is_staff:
           raise HTTPException(401, "Not signed in")
       return StaffUser(id=str(user.id), role="manager" if user.is_admin else "sales")
   ```
   *Sales* see their assigned leads plus unassigned ones; *managers* see all and manage tasks and block lists.
5. **Create the tables** once: run `backend/migrations/leads_schema_postgres.sql` on the production database, or turn it into an Alembic migration if the site uses Alembic. All tables start with `leads_`, so they cannot clash.
   If the Leads tables already exist from the standalone version, also call `upgrade_schema(engine)`, `upgrade_indexes(engine)` and then
   `fill_search_text(engine)` from `app.leads.db` once at start (or write the same as an Alembic migration): they add
   the columns of later versions (`NEW_COLUMNS` in `db.py`) and fill the search text of older leads.
6. **Settings** (environment variables, see `backend/.env.example`):
   - `LEADS_AGENT_SECRET`: a long random secret, the same value as `AGENT_SECRET` on the agent VPS.
   - `LEADS_AGENT_ALLOWED_IPS`: the agent VPS's public IP (recommended).
   - `LEADS_ADMIN_TOKEN` is **not needed** once step 4 is done.
7. **Reverse proxy:** `/internal/agent/*` should only be reachable from the agent VPS IP (firewall or nginx `allow`/`deny`). It is also HMAC-signed, so this is a second lock.

## 2. Frontend (React)

1. Copy `frontend/src/leads/` into the main React app, e.g. `src/admin/leads/`.
2. Add a staff-only route that renders `<LeadsApp />`, for example `/admin/leads`.
3. Tell it how to call the API (once, at app start):
   ```ts
   import { configureLeadsApi } from "./admin/leads/api";
   configureLeadsApi({ baseUrl: "", headers: () => ({ Authorization: `Bearer ${getAccessToken()}` }) });
   ```
   If the site uses cookie sessions, pass `headers: () => ({})`; requests are sent with `credentials: "same-origin"`.
   Add `onUnauthorized: () => redirectToLogin()` so an expired session goes back to the site's login page.
4. Styles are in `leads.css`, all prefixed `ld-`, with light and dark mode. Adjust the colour variables at the top to match the site.
5. Copy `frontend/public/leads-sw.js` to the site's public root (served as `/leads-sw.js`). Alerts use it only on
   phones, where Chrome shows pop-ups only through a service worker. It caches nothing.

## 3. Agent (separate VPS)

See `agent/README` section in the main `README.md`: copy `agent/`, fill `.env`, `docker compose up -d`, then `docker compose exec ollama ollama pull qwen2.5:7b`.

## 4. Checklist before go-live

- [ ] Tables created on production PostgreSQL
- [ ] `require_staff` uses the site's login; non-staff get 401
- [ ] `LEADS_AGENT_SECRET` set on the website **and** `AGENT_SECRET` on the agent (same value, 64 hex characters)
- [ ] `/internal/agent/*` limited to the agent IP
- [ ] Agent shows **online** on the Leads page
- [ ] Bot info page created at the URL in `AGENT_BOT_INFO_URL` (who is crawling, contact for opt-out)
- [ ] Existing customers and competitors added to the **Block list**
- [ ] First 3–5 search tasks created from the sales team's real searches
