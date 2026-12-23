# Deploying KJS Leads on the production server (kjs-prod)

This is written for **your** server: AlmaLinux 10, 2 vCPU / 8 GB, Nginx on ports 80/443, and the main website, monitoring and mail already running in Docker.

Leads gets its own folder and its own containers. Your server's Nginx sends **https://leads.kjsindia.com** to it, the same way it already sends traffic to the other apps.

```
Internet ─► Nginx on the server (80/443, HTTPS)
              ├─► 127.0.0.1:8080  main website      (already there, untouched)
              ├─► 127.0.0.1:8081  monitoring        (already there, untouched)
              ├─► 127.0.0.1:8100  mail API          (already there, untouched)
              └─► 127.0.0.1:8082  KJS Leads  ◄── NEW
                                    ├─ backend ─ its own PostgreSQL
                                    └─ agent ─ SearXNG (web search)  [+ AI later]
```

**What this adds to the server, and nothing else:**
- the folder `/opt/kjs-leads`
- one Nginx file, `/etc/nginx/conf.d/leads.kjsindia.com.conf`, plus its HTTPS certificate
- one nightly backup line in root's crontab

**What it doesn't touch:** the firewall (HTTP/HTTPS are already open), the other apps, their databases and their Nginx files.

**Memory:** about 1 GB, rules only. The server has about 4.8 GB free. Every Leads container has a CPU and memory cap, so the main website always keeps room.

**Time:** about 30–40 minutes.

> 🔒 **Golden rule on this server:** run `docker compose` commands **only inside `/opt/kjs-leads/deploy`**. In another folder, the same command would act on the main website or the other apps.

---

## Step 1: Read-only checks (changes nothing)

Log in to the server and run:

```bash
echo "== Nginx site files"; ls /etc/nginx/conf.d/
echo "== Domains served"; nginx -T 2>/dev/null | grep -E '^\s*server_name' | sort -u
echo "== Certbot"; which certbot || echo "certbot NOT installed"
echo "== Certificates"; ls /etc/letsencrypt/live/ 2>/dev/null || echo "no letsencrypt folder"
echo "== Port 8082"; ss -tlnp | grep ':8082 ' || echo "8082 free"
echo "== Nginx may proxy?"; getsebool httpd_can_network_connect 2>/dev/null || echo "SELinux off"
echo "== Cron"; which crontab || echo "crontab NOT installed"
```

What to do with the answers:

| You see | Do |
|---|---|
| `8082 free` | Nothing. ✅ |
| something on 8082 | Use another free port (e.g. 8083): change `LEADS_PORT` in step 5 and `127.0.0.1:8082` in step 6 |
| `certbot NOT installed` | Step 7 shows how to install it |
| No `/etc/letsencrypt` folder, but the other sites do use HTTPS | **Stop and tell Claude.** Your certificates come from somewhere else (e.g. Cloudflare), so step 7 changes. |
| `httpd_can_network_connect --> off` | Step 6 shows the fix. It's probably already `on`, since Nginx proxies to the other apps. |
| `leads.kjsindia.com` already in "Domains served" | **Stop and tell Claude.** It's already used for something. |

## Step 2: DNS

Where kjsindia.com's DNS is managed (Hostinger hPanel → *Domains* → *DNS / Nameservers*, or your domain company), add:

| Type | Name | Points to |
|---|---|---|
| A | `leads` | the server's IP (the same IP `kjsindia.com` points to, if the main site is on this server) |

Check it on the server. It should print the server's IP:

```bash
getent hosts leads.kjsindia.com
```

It can take minutes to a few hours. You can continue with steps 3–6 meanwhile. Step 7 (HTTPS) needs it working.

## Step 3: Pack the project on your PC

Double-click **`deploy\make-package.bat`**. It creates `C:\Users\shirv\OneDrive\Desktop\lead\kjs-leads.tar.gz`, about 100 KB, with no secrets inside.

## Step 4: Upload it

In **PowerShell** on your PC (replace `SERVER_IP`):

```powershell
cd C:\Users\shirv\OneDrive\Desktop\lead
scp kjs-leads.tar.gz root@SERVER_IP:/root/
```

> If you normally use Hostinger's browser terminal and `scp` can't connect, upload the file with any SFTP program (WinSCP, FileZilla) to `/root/`.

## Step 5: Unpack, create secrets, start

On the server:

```bash
mkdir -p /opt/kjs-leads
tar -xzf /root/kjs-leads.tar.gz -C /opt/kjs-leads
cd /opt/kjs-leads/deploy
bash make-env.sh
```

`make-env.sh` creates `.env` with new random passwords and prints the **login token**. **Save it in a password manager.** The sales team uses it to log in.
(To see it again later: `grep LEADS_ADMIN_TOKEN /opt/kjs-leads/deploy/.env`)

If step 1 showed 8082 is taken, edit the port now with `nano .env` (change `LEADS_PORT=`).

Start Leads (the first time takes 5–10 minutes):

```bash
docker compose up -d --build
docker compose ps
```

You should see 5 containers, `kjs-leads-web-1`, `-backend-1`, `-db-1`, `-agent-1` and `-searxng-1`, all **running** (and `db` **healthy**).

Test locally, before Nginx is involved:

```bash
curl -s http://127.0.0.1:8082/ | grep -o '<title>.*</title>'
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8082/api/leads/agent-status
```

Expected: `<title>KJS Leads</title>`, then `401`. The 401 is good: it means the backend answers and correctly asks for a login.

## Step 6: Add Leads to the server's Nginx

```bash
cp /opt/kjs-leads/deploy/nginx-leads.conf /etc/nginx/conf.d/leads.kjsindia.com.conf
nginx -t
```

- `nginx -t` says **"syntax is ok" / "test is successful"**: apply it. The live sites keep running through a reload.
  ```bash
  systemctl reload nginx
  ```
- `nginx -t` shows an **error**: do **not** reload. Remove the file (`rm /etc/nginx/conf.d/leads.kjsindia.com.conf`) and send Claude the error.

If step 1 showed `httpd_can_network_connect --> off`, allow Nginx to reach the local port:

```bash
setsebool -P httpd_can_network_connect 1
```

## Step 7: HTTPS certificate

Only once `getent hosts leads.kjsindia.com` shows the server's IP (step 2).

If step 1 said `certbot NOT installed`:

```bash
dnf install -y epel-release
dnf install -y certbot python3-certbot-nginx
systemctl enable --now certbot-renew.timer
```

Then get the certificate. Certbot adds the HTTPS part to the Leads Nginx file by itself:

```bash
certbot --nginx -d leads.kjsindia.com
```

Answer its questions (an email for expiry warnings, accept the terms). If it asks about redirecting HTTP to HTTPS, choose **redirect**.

The certificate renews automatically. To check: `systemctl list-timers | grep certbot`

## Step 8: Check it works

1. Open **https://leads.kjsindia.com**. You should see the padlock and the **KJS Leads** login.
2. Enter the token from step 5.
3. The agent status should show **online** within a minute.
4. **Search tasks** → create a small task (one country, one product) → **Run now**.
5. Watch it on the server:
   ```bash
   cd /opt/kjs-leads/deploy && docker compose logs -f agent
   ```
   Press `Ctrl+C` to stop watching. The agent keeps running.
6. Check the main website still opens normally. It should, since nothing of it was touched.

## Step 9: Nightly backups

If step 1 said `crontab NOT installed`, first run `dnf install -y cronie && systemctl enable --now crond`.

```bash
(crontab -l 2>/dev/null; echo "30 2 * * * cd /opt/kjs-leads/deploy && bash backup.sh >> /var/log/kjs-leads-backup.log 2>&1") | crontab -
cd /opt/kjs-leads/deploy && bash backup.sh
```

The backup runs every night at 02:30 into `/opt/kjs-leads-backups`, and the last 14 days are kept. Once a month, also copy one to your PC:

```powershell
scp "root@SERVER_IP:/opt/kjs-leads-backups/leads-*.sql.gz" C:\Users\shirv\Documents\
```

**Done.** ✅

---

## Free AI models (version 0.4, no server memory needed)

The agent can use free hosted AI services instead of (or before) the local Ollama. They run on the services' own
computers, so the server needs no extra memory. The agent asks them **in order**. When one is at its free limit, refuses
the key, or keeps failing, it is **rested** and the next one answers; it is asked first again when its limit should have
reset. If none can answer, the agent uses its rules, as with the AI off, so leads keep coming.

1. Sign up (free, **one account per service**: extra accounts to get around a limit break the services' terms) and
   create an API key:
   - Gemini: https://aistudio.google.com/apikey
   - Groq: https://console.groq.com/keys
   - Mistral: https://console.mistral.ai/api-keys (free "Experiment" plan)
   - Zhipu GLM (China): https://z.ai, API keys. The GLM "Flash" models are free. With an account on the China
     site (bigmodel.cn) also set `AGENT_AI_ZHIPU_URL=https://open.bigmodel.cn/api/paas/v4`
   - Qwen (Alibaba Model Studio, Qwen's own service): https://modelstudio.console.alibabacloud.com. **Free quota for
     new accounts only, then it charges.** Turn on the option that stops calls when the free quota is used up.
   - SiliconFlow (China): https://cloud.siliconflow.cn. Some Qwen models are free on the China site; sign-up may
     need a Chinese phone number. Skip it if you can't sign up.
   - OpenRouter: https://openrouter.ai/keys (only models whose name ends in `:free` cost nothing: Qwen, GLM, Llama;
     about 50 free requests a day for the whole account)
2. Put the keys in `.env` and restart the agent:
   ```bash
   cd /opt/kjs-leads/deploy
   nano .env        # fill the AGENT_AI_..._KEY= lines for the services you signed up for
   docker compose up -d agent
   docker compose logs agent | grep "AI:"     # e.g. "AI: gemini > groq:gpt-oss-20b > groq:qwen3-32b > zhipu:glm-4.7-flash ..."
   ```
3. After a run, open **Runs**. A line like `AI: gemini: 25 answers · groq: 4 answers, at its limit 1×` says which
   models answered. `key or model name refused, check .env` means a wrong key or an old model name: set a current one
   with `AGENT_AI_<NAME>_MODEL` (see the service's model list) and restart the agent.

Default order and models (each can be changed in `.env`; several models per service, comma-separated):

| Service | Default models | Free? |
|---|---|---|
| gemini | gemini-flash-latest | Free tier |
| groq | openai/gpt-oss-20b, qwen/qwen3-32b | Free tier |
| zhipu | glm-4.7-flash, glm-4.5-flash | Free Flash models |
| mistral | mistral-small-latest | Free "Experiment" plan |
| qwen | qwen-flash, qwen-plus | Free quota for new accounts, then paid |
| siliconflow | Qwen/Qwen3-8B, Qwen/Qwen2.5-7B-Instruct | Free models on the China site |
| openrouter | qwen/qwen3.8-27b:free, z-ai/glm-4.7-flash:free, meta-llama/llama-3.3-70b-instruct:free | ~50 free requests a day |
| ollama (local) | AGENT_OLLAMA_MODEL, e.g. `qwen2.5:3b,qwen2.5:1.5b` | Free, uses server memory |

A model that is busy is rested and the next model (of the same service or the next service) answers. A used-up
daily quota or a wrong key rests every model of that service; a wrong model name rests only that model.

Good to know:
- The Chinese services (Zhipu, Alibaba Qwen, SiliconFlow) store data under Chinese law. The agent sends them only
  public website text, the same as the others.
- Free tiers may use what is sent to them to improve their models. The agent sends only text from public websites,
  never anything from the Leads database.
- Free limits and model names change without notice. Leaving a service out just means the others answer more.
- Contacts are still read only by rules from the page; every AI answer is checked as before.
- When most runs say `rules only for …` or `at its limit` all day, the free limits are too small: that is the time to
  look at a paid model (PROJECT_STATUS.md section 6).

## Send to portal (version 0.5)

Sales press "Send to portal" on a lead, or on ticked rows, and the lead becomes a buyer record in the KJS portal
(kjs-global-site), where auto-assign gives it out. Both apps run on this server and talk over a private Docker
network; nothing goes over the internet.

1. Once, on the server: `docker network create kjs_leads`

2. Make one secret (32+ characters): `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`

3. In this folder's `.env`, uncomment `COMPOSE_FILE=docker-compose.yml:docker-compose.portal.yml`, and set
   `LEADS_PORTAL_URL=http://kjs-backend:8000` and `LEADS_PORTAL_SECRET=<the secret>`.

4. In the portal's `.env`, set `LEAD_AGENT_SECRET=<the same secret>`, and in its `config/modules.ini` set
   `lead_agent = admin` (admins first) or `on`. Run the portal's `./deploy.sh`: it joins the network by itself.

5. Here: `docker compose up -d`.

6. Check: open a lead with a verified email, press "Send to portal". It should say "Sent to portal". If the portal
   can't be reached, the lead says "Waiting" and is tried again every 5 minutes (LEADS_PORTAL_EVERY_SECONDS), with a
   longer wait after each try; after 10 tries (LEADS_PORTAL_MAX_TRIES) it says "Not sent" and can be sent again.

Only leads with a usable email or phone go (never a guessed or dead one), never a lead still in Review or one that
opted out. A buyer the portal already has comes back as "Already in the portal".


## Turning on the AI (later, optional)

Wait about a week, then check there's room. Run `free -h`: the **available** column should show **at least 4 GB**.

```bash
cd /opt/kjs-leads/deploy
nano .env        # remove the "# " in front of these two lines:
                 #   COMPOSE_PROFILES=ai
                 #   AGENT_OLLAMA_URL=http://ollama:11434
docker compose up -d
docker compose exec ollama ollama pull qwen2.5:3b     # ~2 GB download, one time
docker compose restart agent
```

The AI is capped at **1 CPU core and 3 GB**, so the main website always keeps the other core. Expect about one page per minute, which is fine for background work.

Watch for a day with `docker stats --no-stream` and `free -h`. If the main website gets slow, turn the AI off again: put the `# ` back on both lines, then run `docker compose up -d --remove-orphans`.

## Turning on the browser for JavaScript websites (later, optional)

Some company websites show their email and phone only after JavaScript runs, so the normal fast read sees nothing. The agent can then open **up to 2 pages** of that site in a headless Chromium browser. It only does this when the fast read found **no email or phone**, one page at a time, with the same robots.txt and politeness rules.

It needs about **500 MB more memory** while it runs. Check `free -h` first: **available** should be at least 2 GB.

```bash
cd /opt/kjs-leads/deploy
nano .env        # remove the "# " in front of these two lines:
                 #   AGENT_BROWSER=1
                 #   AGENT_MEM_LIMIT=1280m
docker compose up -d --build agent      # rebuilds the agent with the browser, about 300 MB download, one time
docker compose logs agent | grep -i browser
```

The log line `Browser: on` means it's ready. The first time a site needs it, you'll also see `Browser fallback started (Chromium)`.

To turn it off: set `AGENT_BROWSER=0`, then run `docker compose up -d --build agent`.

## Everyday commands

Always run these inside `/opt/kjs-leads/deploy`:

| What | Command |
|---|---|
| Is Leads running? | `docker compose ps` |
| Watch the agent | `docker compose logs -f agent` |
| Backend errors | `docker compose logs --tail 100 backend` |
| Memory / CPU of everything | `docker stats --no-stream` and `free -h` |
| Restart Leads | `docker compose restart` |
| Stop Leads (data kept) | `docker compose down` |
| Start again | `docker compose up -d` |
| Back up now | `bash backup.sh` |
| Restore a backup | `bash restore.sh /opt/kjs-leads-backups/leads-YYYY-MM-DD_HHMM.sql.gz` |

Leads restarts by itself after a crash or a server reboot.

## Updating to a new version

1. On your PC, double-click `deploy\make-package.bat`.
2. Upload it: `scp kjs-leads.tar.gz root@SERVER_IP:/root/`
3. On the server:
   ```bash
   cd /opt/kjs-leads/deploy
   bash backup.sh
   tar -xzf /root/kjs-leads.tar.gz -C /opt/kjs-leads
   docker compose up -d --build
   ```

Your `.env`, database and AI model are kept. The Nginx file isn't overwritten, so certbot's HTTPS part stays.

### If the server has the code as a git folder

On `kjs-prod` the code is a git copy at `/var/www/lead-harvesting` (not `/opt/kjs-leads`). There, update with:

```bash
cd /var/www/lead-harvesting/deploy
bash backup.sh
git pull
docker compose up -d --build
docker compose restart searxng        # SearXNG reads its settings file only when it starts
```

**Check the containers were rebuilt.** The `CREATED` column of `docker compose ps` should say "seconds/minutes ago" for
`agent`, `backend` and `web`. The badge on the Leads page shows the agent's version, for example **Agent online · v0.3.0**.

### Version 0.3 notes

- **Take the backup first** (`bash backup.sh`). At start the backend adds four columns by itself:
  `leads_contacts.department`, `leads_search_tasks.feed_urls`, `leads_companies.search_text` and
  `leads_companies.alert_at`, then fills `search_text` for the leads already there (a few seconds for thousands of
  leads). Existing data isn't changed.
- **Rebuild all three containers** (`agent`, `backend`, `web`): the Leads page has new filters, department tags, the
  feed source and a new alert check (`GET /api/leads/alerts`). An old page with a new backend still works.
- New optional setting `AGENT_AI_LIST_CHUNKS` (default 20): with AI on, how many 120-line parts of one official list
  or PDF the AI splits into companies. With AI off (the default on `kjs-prod`) nothing changes: the rules do it.
- Leads that older agents gave up after a website outage are sent again when the new agent starts.
- New source on the task form: **News and buy-request feeds**. Paste RSS / Atom links, for example a Google Alert set
  to "Deliver to: RSS feed" for `"looking for" "instant coffee" supplier`.
- Phones: the Leads page now registers a small file `/leads-sw.js` so pop-ups work on Android Chrome. Nothing to set up.

### Version 0.2.1 notes

- The backend adds one column (`leads_task_runs.details`) to the database by itself when it starts. Nothing to do,
  and existing data isn't touched. (Take the backup first anyway.)
- Two new settings, both optional: `AGENT_SEARCH_DELAY` (seconds between web searches, default 7) and
  `AGENT_MAX_SITE_LOOKUPS` (map shops without contacts looked up on the web per run, default 20).
- **Map search (OpenStreetMap) only works when a task has cities.** Add them in the task's Edit, one per line.
- Check the server isn't banned by the public map server (this happened to the office PC in Dec 2026):
  ```bash
  curl -s --data-urlencode 'data=[out:json];node["shop"="wholesale"](-33.9,151.1,-33.8,151.2);out 1;' https://overpass-api.de/api/interpreter | head -c 200
  ```
  Good: it starts with `{"version"`. Bad: `"Your queries are permanently banned"`. The task's **Runs** then show
  "osm failed … refused". See PROJECT_STATUS.md for the options.

## Changing settings

Run `nano /opt/kjs-leads/deploy/.env`, then `docker compose up -d`.

- **New login token** (for example when someone leaves): set `LEADS_ADMIN_TOKEN` to the output of `openssl rand -hex 16`. Everyone logs in again.
- **Main website feels slow:** set `AGENT_CONCURRENCY=1`.
- **Never change `POSTGRES_PASSWORD`** after the first start.

## If something goes wrong

| Problem | Check |
|---|---|
| `https://leads.kjsindia.com` shows the **main website** or another site | Nginx doesn't have the Leads file, or wasn't reloaded. Check `ls /etc/nginx/conf.d/` then `nginx -t && systemctl reload nginx` |
| **502 Bad Gateway** | Leads isn't running (`docker compose ps`), or SELinux is blocking it (step 6, `setsebool`). Test `curl -I http://127.0.0.1:8082/` on the server. |
| certbot fails | DNS not ready yet (`getent hosts leads.kjsindia.com`). Try again later. |
| "That token was not accepted" | Copy it again from `grep LEADS_ADMIN_TOKEN .env`, with no spaces |
| Agent offline | `docker compose logs --tail 50 agent` |
| A container keeps restarting | `docker compose logs --tail 100 <name>` and `docker stats --no-stream` |

## Removing Leads completely

```bash
cd /opt/kjs-leads/deploy
bash backup.sh                         # keep a last copy
docker compose down -v                 # -v DELETES the Leads database and agent data
rm /etc/nginx/conf.d/leads.kjsindia.com.conf && nginx -t && systemctl reload nginx
crontab -l | grep -v kjs-leads | crontab -
```

The main website, monitoring and mail are not affected.

## Security notes

- The login token gives full access to all leads. Share it only with the sales team, and change it when someone leaves.
- Leads listens only on `127.0.0.1`, so it's reachable only through Nginx. Don't change it to `0.0.0.0`.
- When Leads moves into the main website later, the token login is replaced by the site's normal user login (`backend/INTEGRATION.md`).
