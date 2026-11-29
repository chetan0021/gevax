# GEVAX Phase 7A.1: Independent Architecture, Security and Database Compatibility Audit

**Date:** 2026-11-30  
**Scope:** Read-only code, migration, test and static review of Phase 7A.  
**Overall result:** **BLOCKED for full acceptance** because the configured PostgreSQL revision was deliberately not queried. The implementation is suitable for local development with the existing connectors, subject to the findings below. It is not ready for public or multi-tenant production use, and Google OAuth is not ready to begin.

## 1. Executive summary

The core Phase 7A pattern exists in source: executable connectors are registered in trusted Python code; each action has a strict, versioned Pydantic schema; workflow execution dispatches through that registry; and connection rows do not define executable code. Existing workspace-task and Slack behavior is routed through the shared dispatcher. Future provider listings have no executable capabilities.

Local ownership checks are present on integration lookup, test, disconnect and activity operations. Approval requests bind an immutable workflow version and a snapshot containing the referenced connection, connector and capability versions, and hashes of normalized action parameters. Execution rechecks that snapshot server-side and requires an approved, unused request. The current Slack adapter uses a single environment-backed webhook reference and does not expose its value through the integration API.

These findings are bounded by the current scope: there is no Google OAuth, encrypted per-connection token store, provider-specific permission lifecycle, multi-account connection model, or production identity system. Slack health means “the last local test succeeded and the local credential fingerprint still matches”; it is not a live remote health check. Supabase was not accessed, so migration 0007’s deployed status is unknown.

No critical code-level credential exposure or cross-workspace connection lookup was identified. High deployment risk remains if this local-development application is exposed publicly. Medium findings require work before supporting OAuth or multiple tenants.

## 2. Files and components inspected

- `src/gevax/integration_framework.py`: manifests, registry, connector contract, environment credential resolver, dispatch and built-in providers.
- `src/gevax/services.py`: capability validation, integration snapshots, approvals and workflow execution.
- `src/gevax/integrations.py`: Slack HTTP adapter, URL validation, error mapping and logging.
- `src/gevax/main.py`: integration routes, principal/role dependencies, workflow approval/execution routes and response construction.
- `src/gevax/contracts.py`: strict request/response models and credential-key rejection for workflow node configuration.
- `src/gevax/models.py`: `ToolIntegration`, `ApprovalRequest`, workflow, execution and audit persistence.
- Alembic revisions `0001_initial` through `0007_approval_integration_snapshot` and `alembic/env.py`.
- `src/gevax/static/app.js`, `index.html`, `styles.css`, `workflow-editor.js`.
- Integration, API, service, framework and migration tests, plus the opt-in PostgreSQL and Gemini Live tests.
- Phase 7A implementation report and the relevant project documentation.

No `.env` values were displayed or copied into this report. No application/test source, frontend, or migration was changed. The only created file is this audit report.

## 3. Confirmed architecture findings

`ProviderRegistry` is populated from application-code connector instances. Database rows hold workspace-scoped connection state only. Startup validation checks duplicate provider/capability keys, provider association, executable status, and exact agreement between manifest schemas and strict Pydantic models. `dispatch_capability` validates input and output before returning a result.

Implemented executable capabilities are `workspace.task.create` and `slack.message.send`. The planned Google, Microsoft, GitHub, Jira and Notion catalog rows have no capabilities and do not enter `/v1/tools`.

Slack is a webhook adapter. It uses HTTPS, restricts the host to Slack webhook hosts, disables redirects and retries, bounds request duration, and maps network/provider failures to safe messages. The adapter logs status and duration rather than request URLs, message content, response body or credential.

The UI obtains providers, connection states and action schemas from the backend. The action editor builds inputs from the registered schema. Planned providers have no connect control. These findings do not imply live Slack delivery: all local provider tests stub the sending function or HTTP request.

## 4. Security findings

### Critical

**None identified in the reviewed local implementation.** The audit did not test external services, deployed infrastructure, secret-manager configuration or the actual Supabase database.

### High

**H-01 — Public/production deployment is not safe yet.** Authentication remains a development foundation: the project has a development token endpoint and signed bearer tokens, while optional single-user mode restricts requests to loopback. It is not a reviewed production identity, session-revocation, or tenant-administration system. The default non-production signing secret is intentionally development-only. Do not bind this development configuration to a public interface or expose it through a public tunnel. This is a release blocker, not a request to implement Phase 9 authentication in this audit.

### Medium

**M-01 — Connection health can become stale after the test.** Slack’s connection status is computed from local configuration, its fingerprint and stored `last_tested_at` / failure fields. Approval and execution snapshot checks do not call Slack to confirm that the webhook remains valid. A remote revocation between test and execution is therefore detected by the action request, which is recorded as a failed step; it is not proactively detected by approval validation. Explicit disconnect and failed retest do invalidate approvals.

**M-02 — Permission revision is a placeholder.** The snapshot currently derives `permission_revision` from an empty permissions list and the connector authentication-method label. Current Slack has no OAuth scope grant, so this does not omit a Slack scope change. It is insufficient for an OAuth provider: changed, expanded, revoked or rotated grants would not be represented unless future connector code adds real grant state and approval invalidation.

**M-03 — Slack’s environment credential is server-only but global.** A connection row stores the exact allowed reference `env:GEVAX_SLACK_WEBHOOK_URL`; the resolver rejects all other references. This prevents a workflow from selecting an arbitrary environment variable. However, every workspace connection using that reference resolves to the same server-level Slack webhook. Workspace row access is scoped, but this is not isolated per-workspace Slack credential storage and must not be presented as multi-tenant credential isolation.

**M-04 — Execution history persists action inputs.** `ExecutionStep.input_json` stores action configuration. The current schemas reject credential-shaped keys and the current Slack action schema accepts only message text, but business content in action inputs remains in workflow versions and execution history. Define retention and sensitive-content handling before adding integrations that accept personal or regulated data.

### Low

**L-01 — Rollback can remove data.** Revision 0007’s downgrade drops `approval_requests.integration_snapshot_json`; revision 0001’s downgrade drops the entire metadata schema. The local migration test downgrades only a temporary empty SQLite database. Never use downgrade-to-base as a production rollback plan. Preserve a database backup and use forward corrective migrations for data-bearing environments.

## 5. Approval and permission validation

| Check | Finding |
|---|---|
| Exact workflow version | **Implemented.** Approval references a `WorkflowVersion`; decision and execution verify the same workspace, workflow and current revision. Workflow edits invalidate pending/approved requests. |
| Capability and version | **Implemented for registered capabilities.** Workflow validation rejects unsupported explicit versions; snapshots record the resolved capability key/version and connector version. |
| Normalized action parameters | **Implemented.** The action’s strict model normalizes the payload; a deterministic hash is stored in the approval snapshot. |
| Connection identity/configuration | **Implemented for current connector.** Snapshot includes integration row ID, material configuration revision, provider and health status. The Slack secret itself is not stored in the snapshot; its fingerprint is. |
| Scope/permission changes | **Not implemented generically.** The snapshot’s current permission revision uses an empty permission set; this must be replaced before OAuth. |
| Disconnect / failed retest | **Implemented.** Management routes invalidate workspace approvals that reference that connection. Execution also compares the current snapshot before starting. |
| Remote unhealthy/revoked connection | **Partial.** A failed explicit retest invalidates approvals. Remote health can become stale after a successful test; execution then attempts the action and records any provider failure. |
| Direct API execution bypass | **Not found.** The route requires a current principal; the service independently finds a same-workspace approved request, verifies its version and integration snapshot, and prevents reuse through a unique execution-per-approval constraint. |
| Separation of duties | **Implemented with a local exception.** Requesters cannot approve their own request except in explicit development single-user mode. Approval decisions require an admin principal. |

The execute endpoint permits an authenticated workspace member to run an already approved version. This is a backend-authorized path, not a frontend-button trust decision. Confirm the desired role policy when production authorization is designed.

## 6. Workspace isolation findings

The generic connection list resolves rows using `principal.workspace_id`. Generic connection test and delete queries include both connection ID and workspace ID. Activity first resolves the same scoped row, then filters audit events by workspace and resource ID. The Slack compatibility routes also scope connection reads and updates by workspace. Workflow execution scopes both workflow and approval to the principal’s workspace, then selects the integration by workspace and integration key. No cross-workspace lookup bypass was found in these reviewed paths.

Tests explicitly verify foreign-workspace activity and delete requests return 404, and broader API tests cover workflow tenant isolation. Tests do not explicitly exercise a foreign-workspace POST to the generic connection test route or an attempted cross-workspace execution; the route/service predicates are present, but adding those negative tests is recommended.

Workspace isolation is enforced primarily in application queries. `ToolIntegration` has a workspace foreign key and a unique `(workspace_id, tool_key)` constraint, but there are no composite foreign keys that independently guarantee every referenced object belongs to the same workspace. Keep all database access behind the scoped services/routes and consider composite tenant constraints during a reviewed schema evolution.

## 7. Database and migration compatibility

### Expected schema and migration requirement

The current ORM model `ApprovalRequest` maps a non-null JSON field named `integration_snapshot_json`. `request_approval` writes this field, and response-independent execution reads it to compare the approved integration state. Therefore, a deployed database without this column is **not compatible with the current application**: approval reads/writes can fail with a missing-column database error.

Revision **`0007_approval_integration_snapshot`**, down from **`0006_workflow_version_changes`**, adds this JSON column to `approval_requests` with a non-null `{}` server default if it is absent. Its downgrade removes that column. The local migration test applies the full chain to temporary SQLite and verifies the column; this does not prove the Supabase database is at revision 0007.

### Deployed database status

**BLOCKED / unknown.** No external database was contacted. The local Alembic head is 0007, but that says nothing about the revision currently recorded in Supabase. Do not infer that the earlier reported 0001 application or any other local report proves current database state.

When you choose to inspect it yourself, run these read-only commands from the repository root. The first loads the existing local `.env` into the process and asks Alembic to print the configured database’s current revision. It does not run an upgrade or downgrade. The second prints local migration heads and does not connect to the database.

```powershell
@'
from dotenv import load_dotenv
load_dotenv()
from alembic.config import Config
from alembic import command
command.current(Config("alembic.ini"))
'@ | .\.venv\Scripts\python.exe -

.\.venv\Scripts\alembic.exe heads
```

Do not paste or share the resulting connection string. If `current` reports no revision or an older revision, stop before applying migrations and review the database backup, schema and migration plan first. No migration command was run as part of this audit.

### Connection model and future schema

`ToolIntegration` uses `tool_key` (currently values such as `slack.webhook`) and has `UNIQUE(workspace_id, tool_key)`. There is no separate provider key, external account identity, grant record, OAuth token record, or connection-owner/member model. It supports one row per workspace/tool key, not multiple accounts of one provider in one workspace. Provider and capability identifiers are code-defined and currently consistent through the registry’s mapping from capability to integration key; connection identity is represented by the database row ID.

Future Google OAuth will require a reviewed schema change for multiple provider connections and account identity. Prefer a dedicated connection/grant model with workspace and provider identity, an external account identifier, lifecycle/status/version timestamps, and references to encrypted credentials held in a proper secret store. Do not put access or refresh tokens in `config_json`, workflow data or ordinary API output. This audit does not prescribe or apply a migration.

## 8. Google OAuth readiness

| Requirement | Status in current code |
|---|---|
| Authorization-code OAuth | **Not implemented.** Base connector methods only raise `UnsupportedConnectorOperation`. |
| One-use OAuth state | **Not implemented.** No state generator, persistence, expiry or replay protection. |
| Exact redirect URI validation | **Not implemented.** |
| PKCE | **Not implemented.** |
| Least-privilege scopes | **Interface field only.** `required_permissions` exists in manifests but current executable manifests do not define Google scopes and no grant enforcement exists. |
| Access-token expiry and refresh rotation | **Not implemented.** |
| Revocation | **Not implemented.** Base disconnect only disables a local row and reports `revoked_remotely: false`. |
| Secure token storage | **Not implemented.** The only resolver is a development environment resolver for the Slack webhook. |
| Multiple Google accounts | **Not supported by current uniqueness/model.** |
| Workspace association | **Partially ready.** Existing rows and queries have workspace IDs and are scoped; there is no per-connection account/grant ownership design. |
| Capability-specific permission checks | **Not implemented.** Permission snapshots are placeholders, not effective scope checks. |

**Decision: Google OAuth is not safe to begin as an implementation.** The registry is a useful connector boundary, but first design and review connection identity, secret storage, OAuth state/PKCE/redirect handling, scope grants and refresh/revocation behavior, and approval invalidation on grant changes. A documentation-only design exercise is safe; no OAuth code or credentials were added here.

## 9. Test execution results

Commands run in the existing virtual environment:

```powershell
.venv\Scripts\python.exe -m pytest -q -rs
.venv\Scripts\ruff.exe check src tests
.venv\Scripts\python.exe -m compileall -q src tests
node --check src/gevax/static/app.js
node --check src/gevax/static/workflow-editor.js
```

Results:

- **80 passed, 0 failed, 3 skipped** (`pytest -q -rs`, 11.74 seconds).
- Skipped Gemini Live test: requires `GEVAX_RUN_GEMINI_LIVE_TEST=1` and may make a billable Gemini call. It was intentionally not enabled.
- Two skipped PostgreSQL tests: require `GEVAX_TEST_POSTGRES_URL`. They were intentionally not enabled; neither Supabase nor another PostgreSQL instance was contacted.
- Ruff: **All checks passed.**
- Python compilation: exit code 0.
- Both JavaScript syntax checks: exit code 0.

Slack HTTP behavior and workflow dispatch are tested with monkeypatched HTTP/send functions. These are mocked tests, not live Slack delivery. Tests do cover allowlisted credential references, strict schema rejection, API credential non-disclosure, redacted invalid workflow errors, foreign-workspace activity/disconnect denial, workflow isolation, approval/version binding, duplicate execution rejection, failed retest status, and webhook-fingerprint change invalidation.

Coverage gaps: no explicit cross-workspace generic connection-test negative test; no live provider revocation/health test; no grant/scope change test because OAuth is absent; no per-workspace credential isolation test because Slack uses one server-wide environment credential; no actual database comparison. The opt-in PostgreSQL schema test compares SQLAlchemy metadata with a configured test database but was skipped here.

## 10. Exact issues requiring correction

Before multi-user or OAuth integrations:

1. Keep deployments loopback/local until production authentication and authorization are approved and implemented in the planned phase.
2. Replace the one-row-per-tool connection model with a provider/account-aware model that supports multiple connections per workspace without conflating provider, capability and connection identifiers.
3. Design and adopt secure token storage; keep tokens out of regular JSON configuration, workflow definitions, logs, activity and execution records.
4. Implement OAuth state expiry and replay protection, exact redirect URI allowlisting, PKCE where supported, minimum scopes, token expiry/refresh rotation, disconnect/revocation and safe errors.
5. Replace the empty permission revision with an authoritative grant/scope revision and bind it to approval snapshots; invalidate affected approvals when grants materially change.
6. Define provider health freshness and revalidation rules. Current successful Slack test status can remain “connected” after remote revocation until the next test/action.
7. Add explicit negative API tests for cross-workspace connection test, connection listing and execution, plus tests that credential values never enter workflow definitions, execution outputs/history, activity, logs or exception responses.
8. Review tenant consistency constraints and rollback/data-retention behavior before any production migration.

## 11. Recommended Phase 7B scope

First prepare a design and acceptance checklist for connection identity, secret storage, permissions, health freshness and approval invalidation. Then implement one low-risk, read-only provider connection lifecycle only after the schema/security design is approved. Add negative workspace tests and connector lifecycle tests before enabling write capabilities. Keep Google OAuth and writes out of scope until the OAuth review, redirect setup, test account, scopes and secure token store are ready. Do not deploy publicly before Phase 9 authentication and production access controls.

## 12. Audit result by category

| Category | Result | Basis |
|---|---|---|
| Architecture and registry | **PASS** | Trusted-code registry, strict versioned schemas and common dispatcher confirmed locally. |
| Credential isolation | **FAIL for multi-tenant isolation** | Secret values stay backend-only and the resolver is allowlisted, but every workspace connection resolves the same global Slack webhook. |
| Connector/version validation | **PASS** | Unknown providers and unsupported capability versions are rejected; startup validates manifest/model agreement. |
| Approval and execution controls | **PASS for current Slack/task capabilities** | Exact workflow/action/config snapshot and direct API checks are present. OAuth permission changes and remote health freshness are not implemented. |
| Workspace isolation | **PASS** | Reviewed generic queries and execution paths carry workspace predicates; negative test coverage is incomplete and database constraints are not composite tenant constraints. |
| Database/model compatibility | **BLOCKED** | Source requires migration 0007, but actual configured PostgreSQL revision was not queried by design. |
| Migration behavior | **PASS LOCALLY / CAUTION** | Full chain and downgrade pass on temporary SQLite; downgrade removes data-bearing columns/tables and is not a production rollback plan. |
| Test/static verification | **PASS** | 80 pass, 3 expected external-service skips, Ruff/compile/JS checks pass. |
| Google OAuth readiness | **FAIL / NOT READY** | State, PKCE, redirect validation, scopes, secure token persistence, refresh/revoke, multiple accounts and permission-aware approvals are absent. |
| Public/production security | **FAIL / NOT READY** | Production identity and multi-user access controls are deferred; keep the app local and inaccessible from the public internet. |

**Final:** Phase 7A’s local integration foundation passes the source-level and local-test review with the limits above. Full acceptance remains **BLOCKED** pending the user-run read-only database revision check; production use and Google OAuth remain **not ready**. This audit made no application changes and did not begin Phase 7B.
