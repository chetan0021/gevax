# GEVAX — From Conversation to Execution

GEVAX means **Gemini Enterprise Voice Automation eXecution**. This repository was empty when Phase 1 discovery began. Phase 2 adds the initial backend foundation and documents the implementation boundary.

## What works now

- FastAPI app, request validation, OpenAPI docs, health and database readiness checks.
- Versioned strict API contracts, HMAC signed bearer auth, password verification, workspace-scoped records.
- SQLAlchemy data model and Alembic baseline migration.
- Workflow graph validation (allowlisted nodes, connection integrity, acyclic order).
- Explicit request/review approval with self-approval blocked.
- A real persistent `workspace.task.create` execution tool with execution-step and audit history.
- Text ingestion and workspace-scoped lexical knowledge lookup.
- Optional current web search in voice via a backend-only Tavily key, plus no-key Open-Meteo weather lookup. Search is disabled until explicitly configured and uses a free quota cap.
- Test suite for schema validation, authentication, tenancy, approvals, execution, and database readiness.

## Current limits

The local browser voice demo and Gemini Live adapter are implemented. A real voice session requires the backend Gemini key and consumes its provider quota. Current-information lookup uses an optional free search key; weather uses Open-Meteo under its non-commercial terms. Neither provider path received a live API test during the latest implementation. Production identity, vector search, document parsing, and broader third-party connectors remain outside the current implementation. See [voice search and weather setup](docs/GEVAX_FREE_RESOURCES_AND_SEARCH.md), the [Phase 3 voice report](docs/GEVAX_PHASE_03_GEMINI_LIVE_VOICE.md), and [architecture](docs/ARCHITECTURE.md).

## Get started

See [Local development](docs/LOCAL_DEVELOPMENT.md) for install, environment variables, migrations, seeded identities, test commands, and the end-to-end task workflow. See [API contract](docs/API.md) and [database design](docs/DATABASE.md).

Phase completion: [Phase 1 audit](docs/GEVAX_PHASE_01_AUDIT.md) · [Phase 2 database and backend report](docs/GEVAX_PHASE_02_DATABASE_AND_BACKEND.md) · [Earlier Phase 2 report](docs/PHASE_02_COMPLETION.md).

## License

No license was present in the empty source repository. Choose and add a license before redistributing this project.

