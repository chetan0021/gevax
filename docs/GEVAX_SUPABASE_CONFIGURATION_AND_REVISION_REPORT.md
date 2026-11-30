# GEVAX Supabase Configuration and Revision Report

**Date:** 2026-11-30  
**Scope:** Supabase PostgreSQL configuration and remote revision verification, updated after a local migration-test safety incident. Credentials are intentionally omitted.

## Summary

The project’s persistent `GEVAX_DATABASE_URL` selects PostgreSQL through the Supabase Session Pooler, with SSL required. Application settings and Alembic load the repository-root `.env` explicitly while preserving process-environment precedence. A read-only `SELECT 1` succeeded.

The Supabase database is currently at revision **`0007_approval_snapshot`**, matching the local Alembic head **`0007_approval_snapshot`**. A read-only schema check confirmed the six columns introduced by revisions 0004–0007.

## Important migration-test incident

A migration test was run with the intention of exercising a temporary SQLite database. That test removed the process-level `GEVAX_DATABASE_URL`, but Alembic then loaded the project `.env` with `override=False` and selected the configured Supabase URL. The test unexpectedly ran the forward migration chain against Supabase. Its later schema assertion inspected only the temporary SQLite database and failed, which initially obscured the remote result. I disclosed this immediately and stopped further migration commands.

A separate read-only follow-up verified the remote revision and the expected PostgreSQL columns. The test has since been corrected to set `GEVAX_DATABASE_URL` explicitly to its temporary SQLite URL before Alembic is invoked. No downgrade, manual SQL, database reset, or subsequent remote write was run. This migration was not intentionally approved before it happened; the incident is recorded here for transparency.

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
| Git snapshot from the earlier report-only update | `origin/main` was then at `682a9a4`; that snapshot predates the current free-resource work |
| Current working-tree state | This follow-up is being committed locally; no push is part of this task |
| PostgreSQL connection | PASS |
| Read-only `SELECT 1` | PASS |

Preflight and connection output did not display the connection URL, password, username, or hostname. The successful database connection and `PostgresqlImpl` output establish that Alembic reached PostgreSQL rather than SQLite.

## Revision results

| Check | Result |
|---|---|
| Remote Supabase Alembic revision | `0007_approval_snapshot` |
| Local Alembic head | `0007_approval_snapshot` |
| Revision match | **YES** |
| Schema/data modified | **YES — the forward migration chain ran during the test incident above** |
| Further remote writes after incident | **NO** |

The read-only connection check used the application’s `Settings` and engine to execute `SELECT 1`. Alembic was then run with these read-only inspections:

```powershell
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads
```

The post-incident read-only check reported `PostgresqlImpl` and `0007_approval_snapshot`; local `alembic heads` reports `0007_approval_snapshot (head)`. The remote version now matches local head.

The post-migration schema check found:

| Revision | Column | Type and behavior |
|---|---|---|
| 0004 | `workflow_connections.when` | nullable `varchar` |
| 0004 | `workflow_versions.validation_json` | non-null JSON with `{}` server default |
| 0005 | `execution_steps.started_at` | nullable timestamp with time zone |
| 0005 | `execution_steps.finished_at` | nullable timestamp with time zone |
| 0006 | `workflow_versions.changes_json` | non-null JSON with `{}` server default |
| 0007 | `approval_requests.integration_snapshot_json` | non-null JSON with `{}` server default |

The affected tables had no existing rows at the time of the post-migration read-only count check. The migration changes are additive; they do not drop or rename existing tables or columns. No downgrade is recommended because rollback would drop these fields.

## GitHub publication

The local Git repository is initialized on `main` with commit `682a9a4` (`Initial GEVAX project import`). The user’s PowerShell output confirms that this commit was pushed to `origin` and upstream tracking was configured. Local verification showed `HEAD` and `origin/main` at `682a9a4` after that push, with `.env` ignored and absent from the Git index. The SQLite database, virtual environment, and local caches are also excluded by `.gitignore`.

An earlier report-only update was committed locally but not pushed because the Codex terminal's outbound GitHub connection failed at the configured proxy. The current free-resource implementation is also being kept in a local commit; this task does not push it to GitHub.

## Migration chain and rollback note

The intervening local migrations are additive and include schema-inspection guards:

- **0004 — `0004_phase6_version_validation`:** adds `workflow_connections.when` and `workflow_versions.validation_json`.
- **0005 — `0005_execution_step_timestamps`:** adds `execution_steps.started_at` and `execution_steps.finished_at`.
- **0006 — `0006_workflow_version_changes`:** adds `workflow_versions.changes_json`.
- **0007 — `0007_approval_snapshot`:** adds `approval_requests.integration_snapshot_json`.

Their downgrade functions drop those columns, which would discard data stored in them. No downgrade is recommended. The remote schema was verified after the forward migration; no database backup was available on the Free plan, as shown in the user's Supabase dashboard screenshot.

## Recommended next action

No migration action is currently pending: remote and local heads both equal `0007_approval_snapshot`. Do not rerun `alembic upgrade head` as part of routine verification; use `alembic current` and `alembic heads` for read-only checks.

## Verification limitations

- The local SQLite migration test initially failed after unexpectedly selecting Supabase; it now explicitly selects a temporary SQLite database. A successful rerun was recorded in the task session. Do not infer that the original run was isolated.
- Git verification is based on local Git status/ignore checks and the successful initial-push output supplied by the user. The later report-only commit remains local pending a push from a network-enabled terminal.
- The unintended forward migration is documented above. No later remote writes or provider API calls were performed during the search/weather implementation.
