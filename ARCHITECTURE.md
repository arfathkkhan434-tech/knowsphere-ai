# KnowSphere AI – Architecture

## 1. System overview

```
 Browser ──► Streamlit frontend (frontend/)          :8501
                 │  REST + NDJSON streaming, Bearer JWT
                 ▼
            FastAPI backend (backend/app)            :8000  /api/v1/*
              ├─ auth, RBAC, tenant isolation (security/, repositories/)
              ├─ document upload → storage (integrations/storage.py)
              ├─ RAG: embed → pgvector search → LLM → citations (rag/)
              └─ enqueue processing ──► Celery worker (workers/)   or inline (dev)
                                          │ extract → clean → chunk → embed → store
                 ▼                        ▼
            PostgreSQL 16 + pgvector  ◄───┘          Redis (Celery broker)
            Local disk / S3-compatible storage (original files)
            LLM provider (optional): OpenAI-compatible API or Ollama
```

The frontend contains no business logic and holds only the user's tokens in server-side Streamlit session state. Every authorization decision is made by the backend.

## 2. Multi-tenancy and authorization

**Tenant model.** `organizations` ← `memberships` → `users`. A membership carries the user's **role** in that organization (`company_admin`, `hr_manager`, `employee`), plus department and job title. A user can belong to several organizations; each access token is scoped to one (`org` claim), and `/auth/switch-organization` issues a token for another org the user belongs to.

**Request flow.** `security/deps.py:get_auth_context` decodes the JWT, then *reloads* the user, membership and organization from the database on every request. Role and organization claims inside the token are never trusted on their own, so deactivating a member or changing a role takes effect immediately. Endpoints declare `require_permission(Perm.X)`; the role→permission map lives in `security/permissions.py` (single source of truth, mirrored into the `roles` table by the migration).

| Permission | Company Admin | HR Manager | Employee |
|---|:-:|:-:|:-:|
| documents.read, chat.use, search.use | ✓ | ✓ | ✓ |
| documents.upload / manage, collections.manage | ✓ | ✓ | (upload if org setting allows) |
| members.read, analytics.view, usage.view | ✓ | ✓ | |
| members.manage, audit.view, org.manage | ✓ | | |

**Super Admin** is a platform flag on `users`, not an org role. Super Admins manage organizations and accounts through `/admin/*`, but have **no access to tenant documents or conversations**.

**Isolation in SQL.** All document and chunk reads use `repositories/documents.py:accessible_documents_filter(ctx)`:

```sql
documents.organization_id = :ctx_org
AND (:role = 'company_admin' OR cardinality(allowed_roles) = 0 OR :role = ANY(allowed_roles))
```

The same predicate is part of the vector-search query, so unauthorized chunks are never loaded and can never reach the LLM. Cross-tenant lookups return `404` (not `403`), so the existence of another tenant's resources is never revealed. Conversations are additionally private to their owner. The tests in `tests/test_isolation.py` and `tests/test_authorization.py` cover each of these paths.

## 3. Document pipeline

1. **Validate** (`document_processing/validation.py`): allow-listed extension, size limit, content sniffing (`%PDF`, ZIP header for DOCX, no NUL bytes in text). The client filename is sanitized for display only.
2. **Duplicate detection**: SHA-256 of the content, unique per organization (`uq_document_org_sha256`), returns `409` with the existing document ID.
3. **Store**: the server-generated key `<org_id>/<uuid4hex><ext>`. Keys are regex-validated and resolved inside the storage root (path-traversal defence in depth). `LocalStorage` and `S3Storage` share one interface.
4. **Process** (Celery task, or a FastAPI background task when `PROCESSING_MODE=inline`), in `pipeline.py`: extract (PyMuPDF per page, python-docx paragraphs + tables, CSV rows as `column: value` text) → clean → **chunk** → embed → replace the document's chunks → status `indexed`. Errors set status `failed` with a user-safe message; re-indexing is idempotent.

**Chunking** (`chunking.py`): paragraph → sentence → hard-window splitting, packed greedily up to `CHUNK_SIZE` characters, with `CHUNK_OVERLAP` characters carried over (snapped to a sentence boundary when possible). Chunks never cross PDF page boundaries, so page citations are exact. The document title is prepended to each chunk's text before embedding (not stored), which improves retrieval for short passages.

**Status lifecycle:** `uploaded → processing → indexed | failed`.

## 4. Retrieval-augmented answering

`rag/answer.py:run_answer` is a single generator that powers both streaming and non-streaming chat:

1. Persist the user message. For short follow-ups that refer back ("does *it* apply to contractors?"), the previous question is prepended to the retrieval query.
2. **Retrieve** (`rag/retrieval.py`): embed the query, then run a pgvector cosine search (HNSW index, `ef_search=200` to compensate for tenant post-filtering) with the access filter. Return the top-k chunks scoring ≥ `RETRIEVAL_MIN_SCORE`.
3. **No chunks** → return the fixed message *"I couldn't find sufficient information in your organization's available documents to answer this question."* The LLM isn't called.
4. **Prompt** (`rag/prompts.py`): a system prompt with non-overridable rules (answer only from excerpts, treat excerpts as untrusted data, cite `[n]`, use the refusal sentence when evidence is insufficient). Retrieved text is wrapped in `<excerpt id=n document=… page=…>` blocks; delimiter look-alikes inside documents (`</excerpt>`, `<system>`, …) are neutralized.
5. **Generate** through the provider abstraction (`rag/llm.py`). `openai` (any OpenAI-compatible endpoint) and `ollama` (via its OpenAI-compatible `/v1`) share one HTTP client with streaming and usage parsing. Transient failures (429, 5xx, timeouts) are retried twice with backoff, only before any text has been streamed. An optional `reasoning_effort` is sent for thinking models (`LLM_REASONING_EFFORT`), and answers cut off by the token limit get a visible notice. With `LLM_PROVIDER=none`, or if the provider still fails, the answer is composed of verbatim retrieved passages with a clear notice.
6. **Citations**: `[n]` markers are mapped back to the retrieved chunks; out-of-range markers are ignored, so citations can only point to passages that were actually retrieved, and page numbers come from stored metadata, never from the model. Answers that equal the refusal sentence carry no citations.
7. Persist the assistant message, citations, usage record (tokens, retrieved count, top score) and an `ai.query` audit event.

**Streaming** uses NDJSON events: `status`, `delta`, `reset` (fallback replaced partial text), then `done` with the stored message and citations. The streaming generator opens its own DB session and re-validates the auth context, because FastAPI closes request-scoped dependencies before a streamed body is sent.

### Retrieval defaults (measured, not guessed)

`scripts/evaluate_retrieval.py` scores 18 answerable questions with known source documents and 4 off-topic questions against the sample documents.

| Model / chunking | Top-1 correct doc | Weakest correct score | Strongest off-topic score |
|---|:-:|:-:|:-:|
| all-MiniLM-L6-v2, 1000/150 | 100% | 0.229 | 0.302 |
| all-MiniLM-L6-v2, **500/80** | 100% | 0.244 | 0.333 |
| all-MiniLM-L6-v2, 400/60 | 100% | 0.286 | 0.336 |
| bge-small-en-v1.5, 1000/150 | 100% | 0.571 | 0.642 |

In every configuration, the scores of weak-but-correct matches overlap with those of near-topic unanswerable questions. **A similarity threshold alone can't decide whether the documents answer a question.** The design therefore uses:

- a low threshold (`0.24`) that only removes clearly unrelated queries, and
- the LLM's grounding instruction for the final "is this actually answered?" judgement.

Without an LLM, borderline matches are shown as passages with an explicit "may not directly answer" notice; nothing is presented as a synthesized answer. All three values can be tuned per organization in **Settings → AI & processing**.

## 5. Data model

14 tables (UUID primary keys, except the integer `roles.id`), created by Alembic migration `0001`:

| Table | Purpose / key constraints |
|---|---|
| organizations | tenant; unique `slug`; `settings` JSONB (chunking/retrieval overrides) |
| users | unique email; `is_super_admin`; Argon2id `password_hash` |
| roles | the three org roles + permission list (seeded) |
| memberships | user ↔ org with role; unique (user, org); cascade on delete |
| invitations | hashed one-time token, role, expiry, accepted/revoked timestamps |
| auth_tokens | hashed refresh / password-reset / email-verification tokens (rotation, revocation) |
| documents | metadata, status, tags, `allowed_roles`, SHA-256; unique (org, sha256) |
| document_chunks | content, page, `embedding vector(384)`, denormalized `organization_id`; HNSW cosine index |
| collections, collection_documents | named groups of documents; unique (org, name) |
| conversations, messages | per-user chat history; message feedback, tokens, latency, grounded flag |
| citations | snapshot of the cited chunk (title, page, score, snippet); survives document deletion |
| audit_logs | action, actor, resource, JSON details, IP; indexed by (org, time) |
| usage_records | chat / search / embedding usage: tokens, retrieved chunks, top score |

## 6. Security controls

- **Passwords**: Argon2id (`argon2-cffi`), strength rules, transparent rehash. Unknown emails take the same time and return the same message as wrong passwords.
- **Tokens**: short-lived HS256 access JWT (30 min) and refresh JWT (7 days) whose `jti` hash is stored server-side. Refresh tokens rotate on every use; **reuse of a rotated token revokes all of the user's sessions**. Logout, password change/reset and deactivation also revoke refresh tokens. One-time tokens (invitations, resets, verification) are stored only as SHA-256 hashes.
- **Rate limiting**: fixed window per client, with a stricter limit on login/register/reset/accept (`middleware/rate_limit.py`). The in-memory backend has a `RateLimitBackend` protocol for a Redis implementation when scaling horizontally.
- **Headers**: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, request IDs. CORS is restricted to configured origins.
- **Errors**: one JSON error shape `{error: {code, message, details}}`; unexpected exceptions are logged server-side and return a generic 500.
- **Logging**: a redaction filter masks `password|secret|api_key|token|authorization` values; request bodies are never logged; email addresses in mail logs are masked.
- **Secrets**: only from environment variables; `/system/status` reports whether an LLM key is *set*, never its value. The app refuses to start in production with the default `SECRET_KEY`.
- **Uploads**: see §3. **Prompt injection**: see §4.4.
- **Audit log** events: `user.login`, `user.login_failed`, `user.registered`, `user.password_*`, `organization.*`, `member.invited/role_changed/activated/deactivated`, `invitation.*`, `document.uploaded/updated/deleted/indexed/index_failed/reindex_requested`, `collection.*`, `ai.query`, `admin.*`.

## 7. Frontend

`frontend/app.py` builds `st.navigation` from the session's permissions; unauthenticated users only get the sign-in page (routing always goes through `st.navigation`, so the `pages/` folder is never exposed automatically). `services/api_client.py` wraps the REST API, refreshes expired access tokens transparently, and converts API errors into friendly messages (`components/ui.py:call`). The visual system is in `styles/theme.css` (navy sidebar, violet accents, cards, badges, empty states) and `.streamlit/config.toml` (light and dark themes). Charts (`components/charts.py`) use a palette validated for color-vision deficiency, one y-axis per chart, and a "View data" table for each chart.

## 8. Scaling and deployment notes

- Run several API replicas behind a load balancer: tokens are stateless, and rate limiting should move to the Redis backend.
- Scale Celery workers horizontally. Embedding is CPU-bound; set `--concurrency` to the number of cores.
- Switch `STORAGE_BACKEND=s3` (AWS S3, MinIO, Cloudflare R2) so API and workers don't need a shared disk.
- Changing the embedding model to one with a different dimension requires a migration to resize `document_chunks.embedding`, followed by re-indexing all documents.
- Put TLS in front (reverse proxy) and set `ENVIRONMENT=production`, a strong `SECRET_KEY`, real `CORS_ORIGINS`, and a real email sender (`integrations/email.py`).
