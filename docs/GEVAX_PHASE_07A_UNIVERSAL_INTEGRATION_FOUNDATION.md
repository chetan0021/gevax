# GEVAX Phase 7A: Universal Integration Foundation

**Project:** Gemini Enterprise Voice Automation eXecution  
**Tagline:** From Conversation to Execution  
**Status:** Foundation implemented; provider live verification is pending  
**Scope:** Shared integration architecture only. No new external provider was connected.

## 1. Before-change audit

The repository used FastAPI, Pydantic, SQLAlchemy, Alembic, and a static HTML/JavaScript frontend. `workspace.task.create` was executed directly inside the workflow service. Slack had a fixed action definition and validation branch in `services.py`, a Slack-only HTTP helper, provider-specific connection/test/disconnect routes, a fixed Slack panel, and a hardcoded editor option. `ToolIntegration`, approval snapshots, execution history, and audit events already existed and were reusable.

Slack used `GEVAX_SLACK_WEBHOOK_URL` on the backend and stored only an environment reference, channel label, and one-way credential fingerprint in the database. The approval snapshot already compared the configured credential fingerprint. No OAuth provider, reusable connector registry, generic capability dispatcher, managed credential vault, or dynamic integration catalog existed before this change.

Files inspected included `services.py`, `integrations.py`, `main.py`, `contracts.py`, `models.py`, migration history, frontend assets, Phase 7 documentation, and existing integration/workflow tests. The configured Supabase database was not accessed. Local migration `0007_approval_integration_snapshot` remains **unconfirmed as applied**.

### Files created and modified

Created:

- `src/gevax/integration_framework.py` — trusted provider registry, manifests, typed schemas, connector interface, Slack and workspace connectors, credential resolver, and dispatcher.
- `tests/test_integration_framework.py` — registry, manifest, schema, unsupported provider, and credential boundary tests.
- `docs/GEVAX_PHASE_07A_UNIVERSAL_INTEGRATION_FOUNDATION.md` — this report.

Modified:

- `src/gevax/services.py` — registry-based capability validation, approval snapshots, and workflow dispatch.
- `src/gevax/main.py` — provider catalog, workspace-scoped connection/activity APIs, Slack compatibility endpoints, validation error redaction, and startup registry validation.
- `src/gevax/contracts.py` — capability versioning, catalog/connection contracts, and credential-field rejection in workflow node configuration.
- `src/gevax/integrations.py` — retained Slack webhook behavior and made sanitized integration error messages available to API mapping.
- `src/gevax/static/index.html`, `app.js`, `workflow-editor.js`, `styles.css` — provider-driven integration cards/status/activity and backend-driven workflow action options.
- `tests/test_integrations.py`, `tests/test_api.py` — regression coverage for the generic boundary and updated mock seams.

No SQLAlchemy model or Alembic migration was changed. `ToolIntegration`, approval, execution, and audit tables were reused. No SQLite database, Supabase data, migration, or external credential was changed.

## 2. New architecture

```mermaid
flowchart LR
  API[FastAPI routes] --> CAT[Code-owned provider registry]
  API --> CONN[Connection lifecycle operations]
  API --> WF[Workflow services]
  CAT --> MAN[Versioned provider/capability manifests]
  WF --> VALID[Strict capability validation]
  VALID --> APPROVAL[Existing workflow-version approval]
  APPROVAL --> ENGINE[Existing workflow engine]
  ENGINE --> DISPATCH[Common capability dispatcher]
  DISPATCH --> WS[GEVAX workspace connector]
  DISPATCH --> SLACK[Slack webhook connector]
  SLACK --> CREDS[Backend credential resolver]
  CREDS --> ENV[GEVAX_SLACK_WEBHOOK_URL]
  WS --> DB[(Existing workspace/task tables)]
  ENGINE --> LOG[Execution steps and audit events]
  API --> UI[Provider-driven frontend]
```

Only trusted application-code manifests/connectors are executable. Planned providers are informational catalog entries with zero executable capabilities; they are not registered with the execution registry and have no connect button.

## 3. Provider and capability registry

`ProviderRegistry` validates provider manifests and typed capability schemas during registration and again during FastAPI lifespan startup. It rejects duplicate provider keys, duplicate capability keys, mismatched provider IDs, missing schemas/integration keys, unimplemented providers registered as executable, and manifest schema drift.

The executable registry currently contains:

| Provider | Capability | Auth/setup | Risk | Retry/idempotency |
|---|---|---|---|---|
| `gevax.workspace` | `workspace.task.create` v1 | Current workspace context; no external connection | Write | One attempt; duplicate execution remains blocked by existing approval/unique-execution rule |
| `slack` | `slack.message.send` v1 | Backend-configured Incoming Webhook | External communication | One attempt; unsafe to auto-retry |

Each capability declares version, action/trigger type, strict input and output JSON Schemas, required permissions, risk, timeout, retry behavior, idempotency, and approval requirement. The Slack input rejects all fields beyond message text. The workspace task input accepts only title and description. Workflow nodes are pinned to the registered capability version when saved; unknown versions are rejected by server validation and dispatch.

The catalog also reports Google Calendar, Gmail, Drive, Microsoft Graph, GitHub, Jira, and Notion as **planned**. These listings have no action schema, connection action, or workflow editor option. They cannot be dispatched.

## 4. Connector interface and credential boundary

`IntegrationConnector` defines provider description, authorization start/finish hooks, connection health/test, capability execution, and disconnect/revoke hooks. Authorization methods default to an explicit unsupported result; no OAuth route or OAuth behavior was added.

The existing Slack webhook implementation is the first connector. It continues to validate Slack HTTPS host/path, disable redirects, apply the configured timeout, check Slack's `200`/`ok` result, and avoid automatic retry. The `workspace.task.create` tool was moved behind the same dispatcher while preserving its workspace owner, title trimming, and source execution ID.

`SettingsCredentialResolver` currently accepts only `env:GEVAX_SLACK_WEBHOOK_URL`. It resolves the local setting on the server and fails safely for unknown references or missing configuration. The secret does not enter frontend responses, workflow JSON, ordinary connection JSON, activity responses, or application logs. Rejected credential-shaped workflow fields return sanitized request errors without echoing the rejected values.

This is not a production credential vault. Before multi-user OAuth or public deployment, GEVAX still needs a managed secret store/KMS-backed design, key rotation and recovery, OAuth state/redirect/PKCE protections, token refresh/revocation, and Phase 9 user/workspace authorization.

## 5. Execution dispatcher and approval snapshots

`execute_workflow` remains the single workflow engine. For an action node it now resolves the registered capability, checks the explicit version, validates input, resolves the workspace connection where required, dispatches to the connector, validates the connector output, and persists the normalized result. `workflow.condition` continues through its existing condition branch.

Approval snapshots now bind, per external integration:

- Provider and connector version.
- Integration record ID and a material configuration revision.
- Permission revision (currently an empty scope set for Slack plus auth method).
- Workspace policy revision marker.
- Capability key/version, node key, and a hash of normalized action parameters.
- Safe Slack channel label and one-way webhook fingerprint.
- Connection health state.

The raw webhook URL is not included. Workflow version binding continues to hold the exact node parameters. Health test timestamps do not change the material configuration revision. Credential, channel/config, capability, or connection changes cause the approval comparison to fail and invalidate the approval. Slack must have a successful connection test before it can be approved or executed.

There is no database migration for these changes: the existing `integration_snapshot_json` field stores the expanded versioned JSON. This assumes the field exists in the target database; migration 0007 status remains unconfirmed, and was not checked or applied.

## 6. API and frontend

New provider-neutral APIs with real behavior:

| Method and route | Behavior |
|---|---|
| `GET /v1/integrations/catalog` | Returns implemented manifests and informational planned providers, with planned entries carrying no executable capabilities or management endpoints. |
| `GET /v1/integrations/connections` | Returns workspace-scoped, sanitized status and supported capability keys. A connection is `connected` only after a successful test. |
| `POST /v1/integrations/{connection_id}/test` | Runs the connector health test for an enabled workspace connection; records safe audit status. |
| `DELETE /v1/integrations/{connection_id}` | Disables a local connection, invalidates affected approvals, and records an audit event. Remote revocation is only reported if a connector implements it; Slack webhook disconnect does not revoke Slack-side credentials. |
| `GET /v1/integrations/{connection_id}/activity` | Returns recent, workspace-scoped integration audit action names and timestamps; omits arbitrary audit details. |
| `GET /v1/tools` | Returns the executable registry action schemas and capability versions. |

The existing `/v1/integrations`, `/v1/integrations/slack/connect`, `/v1/integrations/slack/test`, and `DELETE /v1/integrations/slack` routes remain as compatibility paths. Slack setup still requires the local backend webhook. Configuration alone is labeled **configured**. A successful test post is required before the state becomes **connected**. A failed retest changes status to **error** and invalidates affected approvals.

There are intentionally no `/authorize` or `/reauthorize` endpoints yet because there is no OAuth implementation to back them. No fake actions are returned from `/v1/tools`.

The integration section now renders provider cards from `/v1/integrations/catalog` and `/v1/integrations/connections`, including categories, capability/risk information, auth method, state, supported Slack controls, and safe recent activity. Planned providers show “not implemented” without connect buttons. The visual workflow editor fetches its executable action options and input schemas from `/v1/tools`; it renders action inputs from those schemas and derives each required integration key from the registry. Workspace task and Slack actions remain available.

## 7. Database and migration status

- `ToolIntegration` is reused; no duplicate provider registry table was created.
- Existing workflow, approval, execution, execution-step, and audit tables are reused.
- No model or migration was added or modified.
- No database connection, `alembic current`, `alembic upgrade`, SQL editor, reset, or Supabase operation was run.
- Migration `0007_approval_integration_snapshot` remains unconfirmed as applied to the configured database.
- Existing SQLite files were not opened, deleted, or migrated by this phase.

The local regression suite creates in-memory SQLite databases for tests. The three skipped tests are provider/database integrations that require separate credentials or configuration; they are not evidence of a live Slack connection or Supabase schema verification.

## 8. Tests and results

Commands run from `C:\Users\Chetan\Documents\GEVAX`:

```powershell
.\.venv\Scripts\python.exe -m compileall -q src tests
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests
node --check src/gevax/static/app.js
node --check src/gevax/static/workflow-editor.js
$env:GEVAX_DATABASE_URL = 'sqlite://'
.\.venv\Scripts\python.exe -m uvicorn gevax.main:app --host 127.0.0.1 --port 8765
# In a second PowerShell window:
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/healthz'
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/readyz'
```

Final results:

- `compileall`: completed with exit code 0.
- `pytest -q`: **80 passed, 3 skipped** in 12.14 seconds.
- `ruff check src tests`: **All checks passed!**
- `node --check src/gevax/static/app.js`: exit code 0.
- `node --check src/gevax/static/workflow-editor.js`: exit code 0.
- Uvicorn startup: completed successfully on `127.0.0.1:8765` with the process-only override `GEVAX_DATABASE_URL=sqlite://`.
- `GET /healthz`: HTTP 200, `{"status":"ok","service":"gevax-api","version":"0.1.0"}`.
- `GET /readyz`: HTTP 200, `{"status":"ready","database":"ok"}`.

The local smoke server used an in-memory SQLite URL override, was bound to loopback, and was stopped after the two health checks. It did not connect to Supabase or create a database file. Slack adapter tests use mocked HTTP. The tests prove connector dispatch and state transitions with mocks; they do **not** prove delivery to a real Slack workspace. No real provider API call was made. Supabase tests that require configured external database access were skipped by the existing test configuration.

Test areas include registry startup/duplicate checks, planned-provider rejection, strict input/output schema validation, unsupported versions, credential-reference allowlisting, workflow task execution regression, Slack mocked delivery/error/timeout behavior, secret non-disclosure, generic catalog/connections/activity APIs, workspace isolation, approval gating before connection test, credential/config change invalidation, failed test status, and existing API/contract/migration regressions.

## 9. How to add a provider

1. Define strict Pydantic request and response models with `extra="forbid"`.
2. Add a code-owned `ProviderManifest` and one `CapabilityManifest` per operation; choose a version, scopes, risk, timeout, retry policy, and idempotency behavior.
3. Implement an `IntegrationConnector` that owns provider API details and never writes directly to unrelated workflow tables.
4. Add an explicit credential resolver reference and lifecycle behavior. Do not put credentials in workflow/config JSON.
5. Register the connector and schema model mappings in `integration_registry()`. Startup validates keys, provider association, and schema equality.
6. Add mocked tests for schema, auth failures, timeout, rate limit, invalid responses, secret redaction, and approval changes.
7. Add a real provider smoke test only with a dedicated test account and report it separately from mocked tests.
8. Add provider setup UI only when the connector exposes implemented management behavior; do not add “Connect” for planned entries.

## 10. Google Workspace readiness and next step

The new registry and capability contract can host future Google Workspace connectors, but Google OAuth and APIs are not implemented. The future connector can use authorization-code OAuth, one-use state, exact redirect URIs, per-capability scopes, refresh/revocation, connection revisions, and backend token handling without changing the workflow engine. It will still require a reviewed credential store and Phase 9 authorization before multiple users or public access.

Recommended next phase after your review: implement **one** Google Workspace connector, with Google Calendar read-only connection verification first and a create-event operation only after test-calendar setup, scope review, approval binding, and a real-service smoke test are ready. Do not begin OAuth or Google API work until you approve this Phase 7A foundation.

## 11. Acceptance status

| Requirement | Status | Evidence / limitation |
|---|---|---|
| Existing architecture inspected first | PASS | Local source, routes, schemas, models, migration files, tests, docs, and frontend reviewed before modifications. |
| Provider and capability registry | PASS | Code-owned manifests; duplicate/version/schema checks run at startup. |
| Strict common capability contract | PASS | Strict Pydantic input/output schemas; unknown fields and unsupported versions rejected. |
| Slack connector uses common interface | PASS | Existing webhook adapter dispatched through shared interface. HTTP tests are mocked. |
| Workspace task capability preserved | PASS | Dispatcher retains workspace scope, task content, and source execution association. |
| Credentials backend-only | PASS | Only allowlisted environment reference; API/validation errors do not echo secret fields. No vault implemented. |
| Approval protections | PASS | Version/connection/config/permission/capability/parameter snapshot checks; test required before approval. |
| Provider-neutral catalog/connections/activity | PASS | New routes are workspace-scoped; unsupported auth routes omitted. |
| Provider-driven frontend | PASS | Catalog and tool APIs drive cards/status/action selector; planned entries have no controls. |
| Database/migrations unchanged | PASS | No DB access or schema changes; migration 0007 remains unconfirmed. |
| Complete automated test suite | PASS | `pytest -q`: 80 passed, 3 skipped. |
| Static checks | PASS | Ruff and both JavaScript syntax checks passed; `compileall` exited 0. |
| Application starts and health/readiness respond | PASS | Uvicorn started on loopback with in-memory SQLite override; both health endpoints returned HTTP 200. |
| Real Slack delivery | BLOCKED / NOT RUN | No live test account/API call used in this phase. |
| Supabase migration verification | BLOCKED / NOT RUN | Explicitly excluded; configured DB status remains unknown. |
| Production/multi-user security | NOT COMPLETE | Auth remains deferred to Phase 9; keep app local-only. |

**Phase boundary:** Phase 7A adds the reusable foundation and preserves the two implemented capabilities. It does not mark Phase 7 complete, implement a new provider, apply migrations, or begin Phase 8.

