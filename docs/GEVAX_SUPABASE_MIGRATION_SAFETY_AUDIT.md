# GEVAX Phase 7A: Supabase Remote Schema and Migration Status

**Updated:** 2026-11-30
**Scope:** Supabase PostgreSQL schema, local Alembic migration chain, and the migration-test safety incident.
**Current result:** Remote revision `0007_approval_snapshot` matches local head. Do not rerun migrations or downgrade.

## Executive summary

An original read-only audit found the remote Supabase revision at `0003_live_voice_foundation`, while the local head was `0007_approval_snapshot`. The four intervening revisions were additive. During a later local test run, the temporary SQLite URL was not forced into Alembic's process environment. Alembic loaded the repository `.env` with `override=False` and unexpectedly applied the forward chain to Supabase. The test then failed while checking its separate empty SQLite database.

The incident was disclosed immediately. A read-only follow-up verified Supabase at `0007_approval_snapshot`, matching the local head, and confirmed all six columns added by 0004–0007. No downgrade, manual SQL, reset, or subsequent remote write was performed. The affected tables had zero rows at the post-migration count check; this does not imply the rest of the database is empty.

The Supabase dashboard screenshot supplied by the user showed no managed backups on the Free plan. The user said a recoverable backup is not needed for this prototype. No backup was created. This leaves recovery risk if a future schema/data problem occurs.

## Schema result

The audit observed the expected 16 ORM application tables plus Alembic's `alembic_version` table. A read-only follow-up confirmed the following additive columns:

| Revision | Table | Column | Type / nullability / default |
|---|---|---|---|
| 0004 | `workflow_connections` | `when` | `VARCHAR(8)`, nullable |
| 0004 | `workflow_versions` | `validation_json` | JSON, non-null, server default `{}` |
| 0005 | `execution_steps` | `started_at` | timezone-aware timestamp, nullable |
| 0005 | `execution_steps` | `finished_at` | timezone-aware timestamp, nullable |
| 0006 | `workflow_versions` | `changes_json` | JSON, non-null, server default `{}` |
| 0007 | `approval_requests` | `integration_snapshot_json` | JSON, non-null, server default `{}` |

These migrations add no indexes or constraints and do not drop or rename existing structures. Downgrades drop the new columns and would discard values written to them later; do not downgrade.

## Migration test safety correction

`alembic/env.py` loads the project `.env` with `override=False`. A test that only deletes `GEVAX_DATABASE_URL` can therefore select the project database. `tests/test_migrations.py` is now fixed to set `GEVAX_DATABASE_URL` explicitly to the temporary SQLite path and also configures Alembic with that same URL. The test's local downgrade applies only to its isolated SQLite fixture.

Future commands that exercise Alembic migrations must set an explicit isolated database URL in the process before running. Do not use `alembic upgrade` or `downgrade` for routine status checks. Read-only checks are:

```powershell
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads
```

Expected: current revision and local head both report `0007_approval_snapshot`.

## Test evidence

At the latest complete run:

- `ruff check` on changed Python files: passed.
- `pytest -q`: 88 passed, 3 skipped (opt-in PostgreSQL/Gemini provider tests).
- JavaScript syntax check with `node --check src/gevax/static/app.js`: passed.
- `alembic heads` and `alembic history`: one linear head, `0007_approval_snapshot`.

The local tests use isolated SQLite fixtures; they do not independently prove live Supabase application behavior. No remote migration command was run as part of the latest search/weather implementation.

## Remaining scope and limitations

RLS policies, Supabase Storage objects, managed schemas, functions, triggers, backup/restore, and production security were outside the verified schema result. The remote/local migration version matches, but no live PostgreSQL integration suite was run in the latest test batch. Do not expose the development-only application publicly while authentication is deferred.

**Current status: schema matches local head.** Preserve the existing database, do not rerun migrations or downgrade, and use read-only revision checks for future status verification.
