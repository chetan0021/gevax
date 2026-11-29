# GEVAX Phase 2: Database and Backend Foundation

**Status:** Complete for the database/backend scope in this phase  
**Date:** 2026-11-29  
**Current migration:** `0002_backend_foundation`  
**Roadmap boundary:** User-facing authentication and account management are deferred to Phase 9. This phase adds no registration, login UI, logout, password reset, invitation, or role-management UI. Existing demo bearer-token support remains only as a development/testing API; local feature work can use the loopback-only single-user context.

## Result

The existing FastAPI and SQLAlchemy application now has a versioned workflow snapshot model, safer PostgreSQL connection management, environment-file loading, a development-only loopback single-user option, repeatable development seeding, and a tested Alembic migration. The existing Supabase database was upgraded in place from `0001_initial` to `0002_backend_foundation`. The local `gevax.db` was also upgraded in place after confirming it was healthy and contained no application rows. No database was reset or recreated, and no existing records were discarded.

The current executable workflow still performs a real in-product action: after validation and a separate approval, the allowlisted `workspace.task.create` tool writes a task and execution history. This phase does not claim that Gemini Live, a frontend, semantic retrieval, or third-party connectors are connected.

### Beginner view of the architecture

- **FastAPI** receives HTTP requests such as “list my agents” and returns JSON.
- **Pydantic contracts** check that request fields have the expected names and types before application logic runs.
- **Service functions** contain workflow, approval, and execution rules; route handlers call these functions.
- **SQLAlchemy models** are Python descriptions of rows and relationships, such as `Workflow` and `WorkflowVersion`.
- **Alembic migration files** are the ordered change instructions that update real database tables. Editing a model alone does not update Supabase.
- **Supabase PostgreSQL** is the hosted database. The local `gevax.db` file is SQLite used for local development and tests.
- **A database session** is a short-lived unit of work for a request. Successful writes commit; errors roll back; the session closes at request end.

So the relationship is: a model describes the intended table shape; a migration applies a reviewed change to a database; the actual table in PostgreSQL is what the running service reads and writes. The PostgreSQL integration test compares these shapes to catch drift.

## Schema and relationships

See [Database design](DATABASE.md) for the ER diagram, full table/index inventory, isolation rules, and retention notes. The model covers workspaces, users, agents, voice sessions/messages, knowledge documents, workflows/nodes/connections, immutable workflow versions, approvals, executions/steps, tool integrations, audit events, and tasks.

Revision 0002 adds:

- JSON configuration for agents.
- Immutable `workflow_versions` snapshots, unique per workflow revision.
- Optional snapshot references from approvals and executions; newly created approvals/executions pin the reviewed definition.
- Composite foreign keys requiring both endpoints of a workflow connection to exist as nodes in that same workflow.
- A data-preserving backfill of snapshots for existing workflows and links from existing approvals/executions.

Foreign keys preserve tenant ownership and referential integrity. Approval/execution snapshots use `ON DELETE RESTRICT`; node edges cascade with node deletion. Uniqueness prevents duplicate workspace email identities, duplicate graph node keys/edges, duplicate integration keys, and multiple executions for one approval. Workspace membership rows are intentionally not modeled: they are part of Phase 9 identity management. Current user rows directly reference one workspace.

### Review of requested entities

| Entity | Current state | Why it exists / relationships / workspace scope |
|---|---|---|
| Demo workspace and owner | Tables/models exist; no demo rows were found in Supabase or the inspected local DB | Seed creates one configured workspace and owner/member rows. The development context resolves the active owner through the configured workspace name; it never invents a user ID. |
| Agent | Present | Workspace-scoped assistant instructions/configuration; workspace FK and index. |
| Voice session and messages | Present | Session belongs to workspace and user; messages belong to session and workspace. Raw audio is not stored. |
| Knowledge document | Present | Workspace-owned text and content hash support lexical retrieval; owner attribution is nullable. |
| Knowledge chunks | Missing by design | Needed when large documents must be split for retrieval. Future rows should FK to document with cascade, carry workspace_id for tenant filtering, and use a unique `(document_id, chunk_index)` plus workspace/document indexes. |
| Embeddings and retrieval metadata | Missing by design | Needed only for semantic/vector retrieval. Choose provider, dimensions, and extension first; index by workspace and vector (for example pgvector HNSW/IVFFlat) only after measured retrieval needs. |
| Workflow and versions | Present | Workflow is workspace-owned; each immutable version is unique per workflow/revision and is pinned by approvals and executions. |
| Workflow nodes/connections | Present | Owned by a workflow/workspace; node keys are unique per workflow; composite FKs prevent dangling or cross-workflow edges. |
| Approvals | Present | Workspace/workflow/requester/reviewer references; binds to the exact workflow version. |
| Executions/steps | Present | Execution references approval, workflow version and workspace; steps are ordered child rows. |
| Integrations | Registry table present; external connectors are not implemented | Workspace+tool key is unique; credential values are not stored, only a future secret reference. |
| Audit events | Present | Workspace-scoped action/resource history with optional actor attribution. |
| Workspace tasks/resources | First-party task table present | Workspace-scoped task produced by the executable demo tool; task links to creator and optional source execution. |
| Workspace memberships | Missing by roadmap choice | Not required by the current direct user-to-workspace model; Phase 9 will add it with the identity/account-management design if multiple workspace memberships are needed. |

## Database audit evidence

Before changes, the Supabase `public` schema matched the then-current models and reported `0001_initial`. The SQLite file passed `PRAGMA integrity_check`, was also at `0001_initial`, and contained zero rows in the inspected application tables. Revision 0002 was applied to Supabase without resetting the project. The local SQLite file was upgraded only after the pre-migration integrity/revision/count check; it remains at the current head.

The opt-in PostgreSQL integration tests now compare expected and actual public tables, columns, primary keys, unique constraints, foreign keys, and indexes. They also test reads/writes, duplicate prevention, invalid foreign keys, and transaction rollback. Test-created rows are rolled back and a follow-up count verified cleanup. No seed or demo account was inserted into the hosted database.

`0001_initial` is an already-applied dynamic metadata baseline. It was not rewritten. Fresh databases created from current code may receive some current model objects during that baseline before 0002 runs; 0002 checks for those objects and safely skips duplicate DDL. Future revisions should be explicit and independent of changing model metadata. Do not use a downgrade as a production rollback strategy: take a database backup and plan a forward fix. Revision 0002 refuses downgrade if agent rows or workflow snapshots exist.

## Backend and local setup

Configuration is loaded from `.env` by `python-dotenv` without overriding process-level settings. The default database remains the local SQLite file. Do not assume a new PowerShell window is connected to Supabase: its environment starts with the SQLite default unless you configure it. The project database settings page is [Supabase Database settings](https://supabase.com/dashboard/project/aoxycmdeagwsfktmvfhl/settings/database). To configure only the current PowerShell session, prompt locally for the password (do not paste it into chat), encode reserved URL characters, and set the environment variable:

```powershell
$securePassword = Read-Host "Supabase database password" -AsSecureString
$passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $databasePassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
    $encodedPassword = [Uri]::EscapeDataString($databasePassword)
    $env:GEVAX_DATABASE_URL = "postgresql+psycopg://postgres.aoxycmdeagwsfktmvfhl:${encodedPassword}@aws-1-ap-south-1.pooler.supabase.com:5432/postgres"
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    Remove-Variable securePassword, databasePassword, encodedPassword -ErrorAction SilentlyContinue
}
```

The password is not saved in a project file; the connection URL remains in that PowerShell process environment until the window closes. Never print it. Then run `alembic current` (checks recorded migration revision), `alembic upgrade head` (applies unapplied migrations; currently a no-op because Supabase is already at head), and `uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000`. Verify with `Invoke-RestMethod http://127.0.0.1:8000/readyz`; expected response is `status = ready`, `database = ok`. Do not put a real connection URL in source, documentation, screenshots, or committed `.env.example`.

For a new local setup:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
Copy-Item .env.example .env
```

Set local development values in `.env` or the current PowerShell session, then run:

```powershell
$env:GEVAX_ENV = "development"
$env:GEVAX_DATABASE_URL = "sqlite:///./gevax.db"
$env:GEVAX_SINGLE_USER_MODE = "true"
$env:GEVAX_DEMO_USER_EMAIL = "owner@localhost"
alembic upgrade head
python -m gevax.seed
uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

The seed command is repeatable and development-only. In both databases inspected for this phase, the demo owner/workspace rows were absent; seed before calling protected APIs. The seed creates the configured workspace and demo users without deleting or changing existing rows. If passwords are not set, it generates random password hashes without printing passwords. Password variables are needed only if manually exercising the existing development token endpoint. `GEVAX_SINGLE_USER_MODE=true` is enabled in `.env.example` for local feature work: it resolves exactly one active owner/admin by configured email and workspace name, then uses that database identity and workspace. Missing or ambiguous matches fail with HTTP 503. The mode is rejected outside development, accepts requests only from loopback clients, and preserves workspace scoping, role checks, and approval separation-of-duties. Keep Uvicorn bound to `127.0.0.1`.

`GET /healthz` checks process liveness; `GET /readyz` checks the database. OpenAPI is available at `/openapi.json` and `/docs`. The full environment reference and commands are in [Local development](LOCAL_DEVELOPMENT.md).

## API contracts

The versioned v1 API and authorization rules are documented in [API contract](API.md) and published by the running service's OpenAPI schema. Agent configuration is now accepted and returned. `GET /v1/workflows/{workflow_id}/versions` returns workspace-scoped immutable snapshots. Approvals bind to a snapshot, and executions use that approved snapshot. Existing routes remain workspace-scoped. Production identity federation and membership management are not included in this phase.

## Test and runtime evidence

Commands run from the repository root on 2026-11-29:

| Check | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q` with default SQLite | **26 passed, 2 skipped** in 4.37s; PostgreSQL-only tests are skipped without the opt-in URL |
| `.venv\Scripts\python.exe -m pytest -q` with the Supabase integration URL in the process environment | **28 passed** in 10.83s, including single-user workspace resolution/ambiguity checks |
| `.venv\Scripts\python.exe -m ruff check src tests alembic --output-format concise` | **All checks passed** after final code changes |
| `alembic current` with default SQLite | `0002_backend_foundation (head)` |
| Uvicorn startup against Supabase, then `GET /healthz` | **HTTP 200**, `status: ok` |
| Same live process, `GET /readyz` | **HTTP 200**, `database: ok` |
| Pre-upgrade SQLite check | `integrity_check: ok`; revision `0001_initial`; inspected app tables had 0 rows |

The PostgreSQL integration suite writes only inside rolled-back test transactions. The migration and readiness checks used the supplied Supabase database connection without saving its password to a project file or echoing it in this report.

## Known limits and risks

- `0001_initial` uses live model metadata; retain it as history and keep future migration files explicit.
- Supabase is not stored as the default local database URL. A fresh terminal defaults to SQLite unless configured privately.
- Backend authorization currently uses the existing signed-token model. Production identity, membership management and PostgreSQL row-level security policies are not part of this phase.
- No workspace membership table, Gemini Live transport, audio capture, frontend, vector embeddings, document chunking, external connector, secret vault, or asynchronous job runner is implemented here.
- Conversation/document text and execution history can persist. Raw audio is not stored. Retention and deletion controls remain future work.
- Single-user mode is strictly for local development and must not be exposed on a public interface.
- The repository has no `.git` metadata, so local changes are not committed or associated with a branch.

## Acceptance checklist

- [x] Intended Phase 2 tables reconciled with existing models; duplicate memberships were not introduced.
- [x] ER diagram and schema/migration instructions documented.
- [x] Additive Alembic migration created and applied to Supabase and SQLite.
- [x] Existing SQLite file integrity/data checked before migration; no application records were removed.
- [x] PostgreSQL schema matches SQLAlchemy tables, columns, PKs, unique constraints, FKs, and indexes.
- [x] Database reads/writes, transactions, duplicate checks, invalid foreign keys, and rollback tested against Supabase.
- [x] Safe repeatable development seed and loopback-only single-user mode tested.
- [x] Configured demo owner resolves only in the configured workspace; missing/ambiguous cases fail closed, and production rejects this mode.
- [x] No-login development context writes into the real configured owner's workspace while keeping workspace and approval safety rules.
- [x] Backend starts and health/readiness return HTTP 200 against Supabase.
- [x] Local SQLite test suite and opt-in Supabase test suite pass; Ruff passes.
- [x] Configuration, API contracts, and local development guide updated.
- [ ] Phase 3 not started; explicit user approval is required before it begins.

**Phase 2 result:** The database and backend foundation is implemented and verified against both the local SQLite file and the existing Supabase PostgreSQL project. Work stops here pending approval for Phase 3.
