# KnowSphere AI

**[Live demo](https://knowsphere-ai-arfath.streamlit.app)**: sign in with `employee@novacrest-demo.example.com` / `TryKnowSphere2026` (the free server may take up to a minute to wake up).

**Enterprise knowledge intelligence platform.** Organizations upload their internal documents; employees ask questions in plain language and get answers grounded in those documents, with citations and page numbers. Built on Retrieval-Augmented Generation (RAG) with PostgreSQL + pgvector.

- **Multi-tenant**: every organization's documents, conversations and analytics are isolated, enforced in SQL.
- **Role-based**: Super Admin, Company Admin, HR Manager, Employee, plus per-document role restrictions.
- **Grounded answers**: the assistant answers only from authorized document passages and says *"I couldn't find sufficient information…"* when the documents don't cover a question.
- **No paid API required**: local embeddings (Sentence Transformers). The LLM is optional: OpenAI-compatible APIs or a local Ollama model. Without one, the assistant returns the most relevant cited passages.

| Layer | Technology |
|---|---|
| Frontend | Streamlit, custom CSS, Plotly |
| Backend | FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, JWT (PyJWT), Argon2 |
| Data | PostgreSQL 16 + pgvector (HNSW, cosine) |
| AI | sentence-transformers (`all-MiniLM-L6-v2`), OpenAI-compatible / Ollama LLMs |
| Documents | PyMuPDF (PDF), python-docx (DOCX), TXT, Markdown, CSV |
| Jobs | Celery + Redis (or inline processing for local development) |

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for build status and test results.

**Deploy it:** [DEPLOYMENT.md](DEPLOYMENT.md) covers a free setup (Streamlit Community Cloud + Render + Neon + Gemini) and a self-hosted Docker setup with automatic HTTPS.

## Screenshots

All data shown is synthetic: *Novacrest Systems* is a fictional demo company.

**AI Assistant:** a grounded answer with numbered citations and the exact source passages (Gemini, about 3 s).

![AI Assistant answering a leave-policy question with cited sources](docs/screenshots/03-ai-assistant.png)

| | |
|---|---|
| **Refusal when the documents don't cover a question**<br>![Assistant refusing an unanswerable question](docs/screenshots/04-refusal.png) | **Overview dashboard**<br>![Overview dashboard with metrics, activity and system status](docs/screenshots/02-overview.png) |
| **Documents:** status, categories, visibility, chunks<br>![Document library](docs/screenshots/05-documents.png) | **Semantic search** with relevance scores<br>![Semantic search results](docs/screenshots/06-semantic-search.png) |
| **Analytics** from live data<br>![Analytics page](docs/screenshots/07-analytics.png) | **Employees:** roles, departments, invitations<br>![Employee directory](docs/screenshots/08-employees.png) |
| **Sign in / create organization / accept invitation**<br>![Sign-in page](docs/screenshots/01-sign-in.png) | |

---

## 1. Quick start with Docker (recommended)

Requirements: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows: WSL 2 backend).

```powershell
# 1. Configure
Copy-Item .env.example .env
# Edit .env: set SECRET_KEY to a long random value, e.g. the output of:
python -c "import secrets; print(secrets.token_urlsafe(48))"

# 2. Build and start PostgreSQL+pgvector, Redis, API, worker and frontend
docker compose up --build -d

# 3. Load the demo organization, users and synthetic documents
$env:DEMO_PASSWORD = "ChooseAStr0ngPassword"
docker compose exec -e DEMO_PASSWORD backend python /app/database/seeds/seed_demo.py
```

The first build downloads CPU-only PyTorch and the embedding model (about 1 GB in total). Migrations run automatically when the backend starts.

| Service | URL |
|---|---|
| Web app | http://localhost:8501 |
| API docs (Swagger) | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |

Useful commands:

```powershell
docker compose logs -f backend worker     # follow logs
docker compose exec backend alembic upgrade head
docker compose exec backend python /app/scripts/create_superadmin.py --email you@company.com
docker compose down                       # stop (data is kept in volumes)
docker compose down -v                    # stop and DELETE all data
```

## 2. Local development on Windows (VS Code)

Requirements: Python 3.12, plus PostgreSQL with pgvector and (optionally) Redis. The easiest way to get the database is to run only that container: `docker compose up -d db redis`.

```powershell
# Create a virtual environment OUTSIDE OneDrive-synced folders (it is large)
python -m venv $HOME\.venvs\knowsphere
& $HOME\.venvs\knowsphere\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env      # set SECRET_KEY; DATABASE_URL points at 127.0.0.1:5432

# Database schema
cd backend
alembic upgrade head
cd ..

# Optional: demo data and a platform Super Admin
$env:DEMO_PASSWORD = "ChooseAStr0ngPassword"
python database/seeds/seed_demo.py
python scripts/create_superadmin.py --email you@company.com

# Run the API (terminal 1)
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload

# Run the web app (terminal 2)
streamlit run frontend/app.py
```

With `PROCESSING_MODE=inline` (the `.env.example` default) uploads are indexed inside the API process, so Redis and Celery aren't needed. To use Celery locally, set `PROCESSING_MODE=celery` and start a worker:

```powershell
cd backend
celery -A app.workers.celery_app worker --loglevel=info --pool=solo   # --pool=solo is required on Windows
```

> **Windows tip:** use `127.0.0.1` rather than `localhost` in URLs. On Windows, `localhost` tries IPv6 first, which adds about 2 seconds to every request when the server listens on IPv4 only.

## 3. Demo accounts

`database/seeds/seed_demo.py` creates **Novacrest Systems (Demo)**, a fictional company, with eight synthetic documents and these users (all share `DEMO_PASSWORD`; if it is unset, a random password is generated and printed once):

| Role | Email |
|---|---|
| Company Admin | admin@novacrest-demo.example.com |
| HR Manager | hr@novacrest-demo.example.com |
| Employee | employee@novacrest-demo.example.com |
| Employee (Sales) | sales@novacrest-demo.example.com |

No passwords are hardcoded anywhere in the project. You can also click **Create organization** on the sign-in page to start a fresh workspace.

## 4. Configuring an LLM (optional)

Retrieval, citations and the refusal behaviour work without any LLM. To get fluent, synthesized answers, set one of these in `.env` and restart the backend (and worker):

**OpenAI or any OpenAI-compatible API** (Azure gateway, Groq, Together, vLLM, LM Studio, ...):

```ini
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
LLM_API_KEY=sk-...                 # your key; never commit it
LLM_BASE_URL=                      # leave empty for api.openai.com, or e.g. http://127.0.0.1:1234/v1
```

**Ollama (free, local):** install from https://ollama.com, then run `ollama pull llama3.1:8b`.

```ini
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
OLLAMA_BASE_URL=http://127.0.0.1:11434        # Docker: http://host.docker.internal:11434
```

**Google Gemini (free tier, via its OpenAI-compatible endpoint):** create a key at https://aistudio.google.com/apikey.

```ini
LLM_PROVIDER=openai
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=your-gemini-key
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MAX_TOKENS=2048
LLM_REASONING_EFFORT=low
```

Notes from testing (December 2026):
- Google retires model names for new users (`gemini-2.5-flash` returned *"no longer available to new users"*). To list the models your key can use, run `docker compose exec backend python -c "import httpx; from app.core.config import get_settings as g; s=g(); print([m['id'] for m in httpx.get(s.llm_base_url + '/models', headers={'Authorization': 'Bearer ' + s.llm_api_key}).json()['data'] if 'flash' in m['id']])"`.
- The newest models can return *"503 high demand"* or answer slowly on the free tier. The *flash-lite* models answered in 1–3 s.
- Thinking models spend part of `LLM_MAX_TOKENS` on hidden reasoning. Use `LLM_REASONING_EFFORT=low` and at least 2048 tokens, or answers can be cut short.
- Retrieved document excerpts are sent to Google with each question. Check Google's data terms before using confidential documents.

After editing `.env`, apply it with `docker compose up -d backend worker`.

If the provider is misconfigured or unreachable, the assistant does not crash. Rate-limit and overload errors (429/5xx) are retried twice automatically. It shows a clear notice and falls back to cited passages. **Settings → AI & processing** shows the current status. API keys are never sent to the browser.

## 5. Running the tests

The backend suite has 126 tests covering auth, authorization, organization isolation, upload, processing, chunking, embeddings, retrieval, RAG answers, citations and the API. Database tests need a **disposable** PostgreSQL+pgvector database, whose schema gets dropped and recreated:

```powershell
# create it once (Docker):  docker compose exec db createdb -U knowsphere knowsphere_test
$env:TEST_DATABASE_URL = "postgresql+psycopg://knowsphere:knowsphere@127.0.0.1:5432/knowsphere_test"
cd backend
python -m pytest              # all tests
python -m pytest -m "not slow"   # skip the test that loads the real embedding model
```

If the database is unreachable, the DB tests are skipped with a message and the unit tests still run.

The UI smoke test signs in as each demo role and renders every page. It needs a running backend and seeded demo data:

```powershell
$env:DEMO_PASSWORD = "..."; python -m pytest frontend/tests
```

Retrieval quality can be measured offline on the sample documents:

```powershell
python scripts/evaluate_retrieval.py --configs 1000:150 500:80 400:60
```

## 6. Project structure

```
├── backend/
│   ├── app/
│   │   ├── main.py               FastAPI app, middleware, routers
│   │   ├── api/v1/               auth, organizations, users, invitations, documents, collections,
│   │   │                         chat, search, analytics, audit-logs, admin, system
│   │   ├── core/                 settings, database, logging (secret redaction), errors
│   │   ├── models/               SQLAlchemy models (14 tables)
│   │   ├── schemas/              Pydantic request/response models
│   │   ├── repositories/         tenant-scoped query helpers (access-control filter)
│   │   ├── security/             passwords, JWT, permissions, auth dependencies
│   │   ├── services/             auth workflows, audit/usage recording
│   │   ├── document_processing/  validation, extraction, cleaning, chunking, pipeline
│   │   ├── rag/                  embeddings, retrieval, prompts, LLM providers, answering
│   │   ├── middleware/           rate limiting, security headers, request IDs
│   │   ├── workers/              Celery app, tasks, dispatch (celery | inline)
│   │   └── integrations/         storage (local / S3), email
│   ├── tests/                    pytest suite
│   └── alembic.ini
├── frontend/
│   ├── app.py                    entry point, permission-aware navigation
│   ├── pages/                    Overview, Assistant, Documents, Collections, Search, Employees,
│   │                             Teams, Analytics, AI Usage, Activity Logs, Settings, Platform Admin
│   ├── components/ layouts/ services/ styles/ utils/ assets/ tests/
├── database/migrations/          Alembic environment + versions
├── database/seeds/seed_demo.py   demo organization, users, documents
├── sample_documents/             synthetic demo documents (hr, policies, technical, public)
├── scripts/                      create_superadmin, generate_sample_documents, evaluate_retrieval
├── infrastructure/               Dockerfiles, Postgres init
├── storage/                      uploaded files (local backend, git-ignored)
├── docker-compose.yml, .env.example, requirements*.txt
```

## 7. Adding your own or public documents

Upload documents through the **Documents** page (PDF, DOCX, TXT, Markdown or CSV, 25 MB by default). To demo with real public documents, use content whose license permits it: for example government publications in the public domain, or documents under Creative Commons licenses that allow redistribution (check attribution and non-commercial terms). Keep a note of each document's source and license, and don't upload personal data you aren't authorized to process. See `sample_documents/README.md`.

Scanned, image-only PDFs have no extractable text. They are marked **Failed** with an explanation; run OCR on them before uploading.

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| Sign-in page says the API is unreachable | Start the backend and check `KNOWSPHERE_API_URL` (default `http://127.0.0.1:8000`). |
| `SECRET_KEY must be set` / insecure-key warning | Set a long random `SECRET_KEY` in `.env`. |
| Embedding dimension error | `EMBEDDING_DIM` must match the model. Changing models with a different dimension needs a new migration and re-indexing. |
| Hugging Face "symlinks" warning on Windows | Harmless; enable Windows Developer Mode to silence it. |
| Documents stuck in *Uploaded* with `PROCESSING_MODE=celery` | The Celery worker isn't running or can't reach Redis. |

## License

MIT. See [LICENSE](LICENSE). The sample documents are synthetic and describe a fictional company.
