# GEVAX Supabase Configuration and Revision Report

**Date:** 2026-11-30  
**Scope:** Persistent local PostgreSQL configuration and read-only remote revision inspection. No remote schema/data writes, migrations, upgrades, or downgrades were run. Credentials and connection identifiers are intentionally omitted.

## Summary

The project’s persistent `GEVAX_DATABASE_URL` now selects PostgreSQL through the Supabase Session Pooler, with SSL required. Application settings and Alembic both load the repository-root `.env` explicitly while preserving process-environment precedence. A read-only `SELECT 1` succeeded.

The Supabase database is currently at revision **`0003_live_voice_foundation`**. The local Alembic head is **`0007_approval_integration_snapshot`**. They do **not** match; the remote database is at the parent revision before four local migrations. No migration was applied.

## Initial configuration problem

At the start of this task, the process environment did not define `GEVAX_DATABASE_URL`, while `.env`, `.env.example`, and `alembic.ini` selected SQLite. The application default also falls back to SQLite when the variable is absent. This caused prior Alembic inspections to use SQLite rather than Supabase.

At the start of the configuration repair, this directory had no `.git` metadata. Git was subsequently initialized, and the user pushed the initial `main` branch to the GitHub repository. The project `.gitignore` excludes `.env`, which is not tracked. No credential was written to `.env.example`, source code, or this report.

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
| `.env` ignored and not tracked | PASS |
| Git branch / upstream | PASS — `main` tracks `origin/main` |
| Initial GitHub push | PASS — user-provided PowerShell output confirms `main` was created on `origin` |
| Current local / remote-tracking commit | One report-update commit ahead; `origin/main` remains at `682a9a4` |
| Working tree | PASS — clean; the report update is committed locally |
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

## GitHub publication

The local Git repository is initialized on `main` with commit `682a9a4` (`Initial GEVAX project import`). The user’s PowerShell output confirms that this commit was pushed to `origin` and upstream tracking was configured. Local verification showed `HEAD` and `origin/main` at `682a9a4` after that push, with `.env` ignored and absent from the Git index. The SQLite database, virtual environment, and local caches are also excluded by `.gitignore`.

This report was then updated in a local follow-up commit. The Codex terminal could not push it because its outbound GitHub connection failed at the configured proxy. Thus, `main` is one commit ahead of `origin/main`; the report update is committed locally but is not yet on GitHub.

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
- Git verification is based on local Git status/ignore checks and the successful initial-push output supplied by the user. The later report-only commit remains local pending a push from a network-enabled terminal.
- No schema/data operations, migration commands, or provider API calls were performed.
