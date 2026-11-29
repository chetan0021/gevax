# GEVAX Supabase Configuration and Revision Report

**Date:** 2026-11-30  
**Scope:** Persistent local PostgreSQL configuration and read-only remote revision inspection. No remote schema/data writes, migrations, upgrades, or downgrades were run. Credentials and connection identifiers are intentionally omitted.

## Summary

The project’s persistent `GEVAX_DATABASE_URL` now selects PostgreSQL through the Supabase Session Pooler, with SSL required. Application settings and Alembic both load the repository-root `.env` explicitly while preserving process-environment precedence. A read-only `SELECT 1` succeeded.

The Supabase database is currently at revision **`0003_live_voice_foundation`**. The local Alembic head is **`0007_approval_integration_snapshot`**. They do **not** match; the remote database is at the parent revision before four local migrations. No migration was applied.

## Initial configuration problem

At the start of this task, the process environment did not define `GEVAX_DATABASE_URL`, while `.env`, `.env.example`, and `alembic.ini` selected SQLite. The application default also falls back to SQLite when the variable is absent. This caused prior Alembic inspections to use SQLite rather than Supabase.

The repository directory has no `.git` metadata, so Git status and tracked-file state could not be queried. The project `.gitignore` contains an `.env` ignore rule. No credential was written to `.env.example`, source code, or this report.

## Configuration changes

- **`.env`** — Updated only `GEVAX_DATABASE_URL` to the supplied Supabase Session Pooler configuration. Other settings were preserved. The password is percent-encoded in the URL and the URL requires SSL. The actual connection string is not included in this report.
- **`src/gevax/config.py`** — Changed dotenv loading to use an explicit path derived from the project root. `override=False` preserves process-level environment-variable precedence.
- **`alembic/env.py`** — Added explicit project-root `.env` loading before reading `GEVAX_DATABASE_URL`, also with `override=False`. Alembic therefore uses the same URL as the application when no process override is set.
- **`.env.example`** — Replaced the SQLite example with a clearly marked, non-secret PostgreSQL Session Pooler placeholder using `postgresql+psycopg`, port 5432, and `sslmode=require`.

The existing project already declares and installs `psycopg[binary]`; no dependency change was needed. SQLite support remains in the engine for isolated local/test configuration.

## Sanitized preflight and connection results

| Check | Result |
|---|---|
| Project `.env` exists and contains database URL | PASS |
| PostgreSQL backend / `psycopg` driver | PASS |
| Supabase Session Pooler endpoint | PASS |
| Session Pooler port 5432 | PASS |
| SSL required | PASS |
| Credentials configured (not printed) | PASS |
| `.env` ignore rule present in `.gitignore` | PASS |
| Git status / tracked status | UNAVAILABLE — this folder has no `.git` directory |
| PostgreSQL connection | PASS |
| Read-only `SELECT 1` | PASS |

Preflight and connection output did not display the connection URL, password, username, or hostname. The successful database connection and `PostgresqlImpl` output establish that Alembic reached PostgreSQL rather than SQLite.

## Revision results

| Check | Result |
|---|---|
| Remote Supabase Alembic revision | `0003_live_voice_foundation` |
| Local Alembic head | `0007_approval_integration_snapshot` |
| Revision match | **NO** |
| Remote status | Four local revisions behind the local head |
| Schema/data modified | **NO** |

The read-only connection check used the application’s `Settings` and engine to execute `SELECT 1`. Alembic was then run with these read-only inspections:

```powershell
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads
```

`alembic current` reported `PostgresqlImpl` and `0003_live_voice_foundation`. `alembic heads` reported `0007_approval_integration_snapshot (head)`.

## Pending migration review

The intervening local migrations are additive and include schema-inspection guards:

- **0004 — `0004_phase6_version_validation`:** adds `workflow_connections.when` and `workflow_versions.validation_json`.
- **0005 — `0005_execution_step_timestamps`:** adds `execution_steps.started_at` and `execution_steps.finished_at`.
- **0006 — `0006_workflow_version_changes`:** adds `workflow_versions.changes_json`.
- **0007 — `0007_approval_integration_snapshot`:** adds `approval_requests.integration_snapshot_json`.

Their downgrade functions drop those columns, which would discard data stored in them after an upgrade. No downgrade is recommended. Before a forward migration, back up the database, inspect the actual remote tables/columns for drift, and review the migration SQL/DDL and expected defaults. Applying these migrations is a schema change and requires separate approval; none was attempted here.

## Recommended next action

Review the four pending migrations and the remote schema, then decide whether to approve a forward `alembic upgrade head` in a separate step. Do not run it until explicitly approved. The current database remains at `0003_live_voice_foundation`.

## Verification limitations

- No test suite was run; verification was limited to sanitized configuration checks, a live read-only `SELECT 1`, and Alembic revision/head inspections.
- Because the working directory lacks `.git`, this report cannot confirm tracked/untracked status or inspect a Git diff. The `.gitignore` entry itself was checked.
- No schema/data operations, migration commands, or provider API calls were performed.
