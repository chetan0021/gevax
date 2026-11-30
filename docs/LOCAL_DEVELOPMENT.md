# Local development

## Requirements

- Python 3.11 or 3.12 (declared range `<3.14`)
- pip and virtualenv support
- SQLite for local use
- PostgreSQL 15+ and psycopg for deployment

## Setup

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
Copy-Item .env.example .env
```

The application loads `.env` with `python-dotenv` without overriding variables already in the process environment. `.env` is gitignored. Keep real credentials local and never paste them into source code or commit them. Example PowerShell session:

```powershell
$env:GEVAX_ENV = "development"
$env:GEVAX_DATABASE_URL = "sqlite:///./gevax.db"
$env:GEVAX_AUTH_SECRET = "local-secret-replace-with-random-32-plus-characters"
$env:GEVAX_SINGLE_USER_MODE = "true"
$env:GEVAX_DEMO_USER_EMAIL = "owner@localhost"
alembic upgrade head
python -m gevax.seed
uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

`.env.example` enables the development-only no-login single-user context. Run the seed command before using protected routes. The API resolves the configured owner inside the configured workspace and fails closed if either is missing or ambiguous. It still applies workspace filters, database role checks, and approval separation-of-duties. This context is rejected outside development and requires loopback requests; keep Uvicorn bound to `127.0.0.1`. The existing `/v1/auth/dev-token` helper is retained for optional API testing; it is not a login screen or production authentication system. Set demo password variables before seeding only if you need to use that helper.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GEVAX_ENV` | `development` | `production` requires a strong auth secret; disables dev token minting |
| `GEVAX_DATABASE_URL` | `sqlite:///./gevax.db` | SQLAlchemy database URL; use `postgresql+psycopg://…` for PostgreSQL |
| `GEVAX_AUTH_SECRET` | local-only fallback outside production | HMAC signing key; use a random secret of at least 32 chars in production |
| `GEVAX_TOKEN_TTL_SECONDS` | `3600` | Signed bearer token lifetime |
| `GEVAX_LOG_LEVEL` | `INFO` | Python logging level |
| `GEVAX_GEMINI_API_KEY` | empty | Server-side Google AI Studio API credential; leave unset until configured locally |
| `GEVAX_GEMINI_LIVE_MODEL` | `gemini-3.8-live` | Live model used by the backend adapter |
| `GEVAX_SEARCH_ENABLED` | `false` | Enables optional Tavily basic search only when a backend key is also configured |
| `GEVAX_TAVILY_API_KEY` | empty | Optional backend-only free-plan search credential; never print or commit it |
| `GEVAX_WEATHER_ENABLED` | `true` | Enables Open-Meteo weather lookup; no key required; free endpoint is non-commercial only |
| `GEVAX_GEMINI_WORKFLOW_MODEL` | `gemini-3.8-flash` | Structured text model used to understand and draft workflows |
| `GEVAX_ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated CORS allowlist |
| `GEVAX_DEMO_OWNER_PASSWORD` | unset | Required only by local seed command; 12+ characters |
| `GEVAX_DEMO_MEMBER_PASSWORD` | unset | Required only by local seed command; 12+ characters |
| `GEVAX_SINGLE_USER_MODE` | `true` in `.env.example`; `false` in code defaults | Development-only loopback context; rejected in production |
| `GEVAX_DEMO_USER_EMAIL` | `owner@localhost` | Active seeded user selected by local single-user mode |
| `GEVAX_DEMO_WORKSPACE_NAME` | `Local Demo` | Workspace the configured demo owner must belong to |
| `GEVAX_DB_POOL_SIZE` | `5` | PostgreSQL SQLAlchemy pool size |
| `GEVAX_DB_MAX_OVERFLOW` | `10` | PostgreSQL pool overflow limit |
| `GEVAX_DB_POOL_TIMEOUT_SECONDS` | `30` | Pool checkout timeout |
| `GEVAX_DB_POOL_RECYCLE_SECONDS` | `1800` | Recycle pooled connection interval |
| `GEVAX_DB_CONNECT_TIMEOUT_SECONDS` | `8` | PostgreSQL connection timeout |

## Migrations and tests

```powershell
alembic upgrade head
alembic current
pytest
```

Avoid `alembic downgrade base` on a database with useful data. Revision 0002 refuses downgrade while workflows or agents exist; on any shared/hosted database take a backup and review a rollback plan first. To use Supabase, set `GEVAX_DATABASE_URL` in the current PowerShell session to a SQLAlchemy URL using the Supabase pooler and password, with reserved URL characters percent-encoded. Then run `alembic upgrade head` and verify readiness with `Invoke-RestMethod http://127.0.0.1:8000/readyz`. Never place credentials in this guide or commit them.

`GET /healthz` checks process liveness; `GET /readyz` verifies database connectivity. API documentation is at `/docs` after startup. `requirements.lock` records the tested Python 3.11 / Windows x64 resolution. The migration baseline is generated from SQLAlchemy metadata; future revisions should be explicit and reviewed before deployment. Back up production data before migration.

## Local workflow execution demonstration

Create a workflow containing a `workspace.task.create` node, call validate, request approval as a member, approve with a different owner token, then submit execution with the returned approval ID. `GET /v1/tasks` will show the created task. This proves one real, persistent in-product action; it does not imply any third-party integration exists.

## Current limits before production

User-facing identity, login/account management and workspace memberships are deferred to Phase 9. Gemini Live real-service validation, browser quality evaluation, ephemeral-token support, provider quotas/cost control, external connectors/secrets store, semantic document chunking/embeddings, retention worker, optimistic workflow revisions, and database-backed background jobs remain future work. Do not expose the development single-user context publicly.

See [Phase 3 Gemini Live setup and test status](GEVAX_PHASE_03_GEMINI_LIVE_VOICE.md) for the official key setup steps. Install the Python SDK with `python -m pip install "google-genai>=1.55,<2"` when package access is available. Verify configuration without printing the key:

```powershell
python -c "from gevax.config import Settings; print('Gemini key configured:', bool(Settings.from_env().gemini_api_key))"
```

This only confirms that a non-empty value loaded; it does not send a request to Google.

For free current web search, follow [GEVAX free search and weather setup](GEVAX_FREE_RESOURCES_AND_SEARCH.md). No Tavily key is required for weather. The lookup features use bounded provider requests and do not call paid Gemini Search grounding.

