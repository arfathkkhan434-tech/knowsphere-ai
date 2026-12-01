# Deploying KnowSphere AI

Two supported options:

| | **A. Free cloud** (recommended for demos and portfolios) | **B. Your own server** (VPS) |
|---|---|---|
| Frontend | Streamlit Community Cloud | Docker + Caddy (HTTPS) |
| Backend API | Render free web service | Docker |
| Database | Neon free Postgres + pgvector | Docker (pgvector/pgvector) |
| Embeddings | Gemini API (`gemini-embedding-2`) | Local model (sentence-transformers) |
| Cost | €0 | ~€5–12/month |
| Trade-offs | API sleeps after 15 min idle (first visit takes ~1 min); 0.5 GB database | You maintain the server |

---

## A. Free cloud: Streamlit + Render + Neon

You need a **GitHub account** (the repository must be on GitHub) and a **Google Gemini API key** (https://aistudio.google.com/apikey). It takes about 20 minutes.

### Step 1: Database on Neon
1. Go to **https://neon.tech** → **Sign up** (with GitHub).
2. **Create project**: name it `knowsphere`, use Postgres version 16 or newer, and choose the **region closest to you** (e.g. *AWS Asia Pacific (Singapore)*; ideally the same region as Render in step 2).
3. On the project dashboard, click **Connect**.
4. **Turn OFF "Connection pooling"** and copy the connection string. It looks like:
   `postgresql://neondb_owner:xxxx@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`
5. Keep it somewhere private (don't paste it in chats or commit it). The pgvector extension is enabled automatically when the app starts.

### Step 2: Backend API on Render
1. Go to **https://render.com** → **Get started** (sign up with GitHub).
2. **New +** → **Blueprint** → connect your GitHub account → select the **knowsphere-ai** repository → **Connect**.
3. Render reads `render.yaml` and asks for these values:

   | Variable | What to enter |
   |---|---|
   | `DATABASE_URL` | the Neon connection string from step 1 |
   | `LLM_API_KEY` | your Gemini API key |
   | `DEMO_PASSWORD` | a password for the **employee** demo accounts, which you may show publicly (min. 10 characters with upper case, lower case and a digit, e.g. `TryKnowSphere2026`) |
   | `DEMO_ADMIN_PASSWORD` | a **different, private** password for the Admin and HR demo accounts |
   | `PUBLIC_DEMO_NOTICE` | text shown on the sign-in page, e.g. `Demo login: employee@novacrest-demo.example.com / TryKnowSphere2026` |
   | `BOOTSTRAP_SUPERADMIN_EMAIL` / `_PASSWORD` | optional platform Super Admin; leave empty if not needed |

4. Click **Apply**. The first deploy takes about 3–5 minutes: install, database migration, then the demo company with 8 documents is indexed via Gemini.
5. When the service shows **Live**, copy its URL, e.g. `https://knowsphere-api.onrender.com`.
6. Test it: open `https://knowsphere-api.onrender.com/health`. It should show `{"status":"ok","database":"ok",...}`.

### Step 3: Frontend on Streamlit Community Cloud
1. Go to **https://share.streamlit.io** → sign in with GitHub.
2. **Create app** → **Deploy a public app from GitHub**.
3. Fill in:
   - **Repository:** `<your-github-name>/knowsphere-ai`
   - **Branch:** `main`
   - **Main file path:** `frontend/app.py`
   - **App URL:** choose one, e.g. `knowsphere-ai`
4. Open **Advanced settings**:
   - **Python version:** 3.12
   - **Secrets:** paste (with your Render URL)
     ```toml
     KNOWSPHERE_API_URL = "https://knowsphere-api.onrender.com"
     ```
5. Click **Deploy**. After about 2 minutes your app is live at `https://<your-app>.streamlit.app`.

### Step 4: Try it
- Open the app. On the first visit it may show **"Waking up the server…"** for up to a minute (the free API sleeps when idle).
- Sign in with the employee demo login, open **AI Assistant**, and ask *"How many sick days do I get?"*
- Sign in as `admin@novacrest-demo.example.com` (with `DEMO_ADMIN_PASSWORD`) to upload documents and invite people.

### How it behaves in this setup
- **Public sign-up is off** (`ALLOW_PUBLIC_REGISTRATION=false`): visitors can't create organizations or burn through your Gemini quota. Add people through **Employees → Invitations**.
- **Updates deploy automatically:** every `git push` to `main` redeploys both Render and Streamlit.
- **Uploaded files** are stored in the database (`STORAGE_BACKEND=database`), because Render's free disk is wiped on every restart.
- **Privacy:** document text is sent to Google for embeddings and answers. Only upload documents you're allowed to share with Google.
- **Limits:** Neon free gives 0.5 GB of storage, Render free has 512 MB RAM and sleeps after 15 min idle, and Gemini's free tier has per-minute and daily limits. The retrieval threshold (`RETRIEVAL_MIN_SCORE=0.72`) was calibrated for `gemini-embedding-2` with `scripts/evaluate_retrieval.py`.
- **Don't switch embedding models** after documents are indexed without re-indexing them; vectors from different models aren't comparable.

### Troubleshooting
| Symptom | Fix |
|---|---|
| Streamlit shows "API not reachable" | Check the Render service is **Live** and the `KNOWSPHERE_API_URL` secret is correct (https, no trailing slash). The first request after idle can take ~1 min. |
| Render deploy fails at `alembic upgrade head` | Wrong `DATABASE_URL`: use the **non-pooled** Neon string, including `?sslmode=require`. |
| Answers show cited passages with a notice | Gemini is rate-limited or busy; wait a minute. Check `LLM_API_KEY` in Render → Environment. |
| Demo login doesn't work | `DEMO_PASSWORD` must meet the password rules. Check the Render logs for "Demo organization ready". |

---

## B. Your own server (Docker + automatic HTTPS)

Requirements: a Linux VPS with **≥4 GB RAM** and ~15 GB of disk (e.g. Hetzner CX22, DigitalOcean, Lightsail, or Oracle Cloud Free Tier ARM), plus a domain whose **A record** points at the server.

```bash
# on the server (Ubuntu)
curl -fsSL https://get.docker.com | sh
git clone https://github.com/<you>/knowsphere-ai.git && cd knowsphere-ai
cp .env.production.example .env.production   # fill in DOMAIN, SECRET_KEY, POSTGRES_PASSWORD, LLM_API_KEY, ...
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build

# demo data (optional)
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production \
  exec -e DEMO_PASSWORD=... -e DEMO_ADMIN_PASSWORD=... backend python /app/database/seeds/seed_demo.py
```

- Only ports **80/443** are exposed. Caddy obtains a Let's Encrypt certificate automatically; PostgreSQL, Redis and the API stay private.
- Firewall: `ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw enable`.
- **Backups:** `docker compose ... exec db pg_dump -U knowsphere knowsphere | gzip > backup-$(date +%F).sql.gz` (run daily via cron and copy off the server).
- **Updates:** `git pull && docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build`.
