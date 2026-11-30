# GEVAX Universal Integration Architecture Review

**Project:** Gemini Enterprise Voice Automation eXecution  
**Tagline:** From Conversation to Execution  
**Review type:** Architecture assessment and implementation plan only  
**Reviewed:** 2026-11-29

> **Current-state addendum (2026-11-30):** The original review below is retained as a historical architecture proposal. Some status statements and its recommended first step are now superseded by the verified implementation audit in [Current integration status and Phase 7B recommendation](#current-integration-status-and-phase-7b-recommendation). The 2026-11-30 addendum is the source of truth for what is implemented today.

The secure connection-manager foundation, local migration proposal, tests, setup guide and outstanding OAuth/API work are tracked in [GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md](GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md).

## Scope and status

This report reviews the repository's integration boundary and proposes an extensible architecture. It does not implement connectors, create provider accounts, request credentials, query or change the configured Supabase database, or apply migrations. No provider credentials were used for this review. Migration `0007_approval_snapshot` exists in the local Alembic history, but whether it is applied to the configured database remains **unconfirmed**. Do not infer database state from the local migration file.

The database and migration review here is limited to local SQLAlchemy models, Alembic source, and application code. The Phase 7 report records the prior automated test evidence; this architecture review did not rerun tests. No Git metadata was available in this workspace (`.git` is absent), so repository branch/commit state could not be verified.

## Executive assessment

GEVAX has the start of real workflow execution: a first-party workspace task action and one external Slack Incoming Webhook action. Slack can post a message to a configured channel, but it cannot read/search messages, manage messages, subscribe to events, or act as a general Slack API connector in the current implementation. The Slack path is provider-specific in its tool catalog, validation, execution, API routes, settings page, editor, and environment configuration. The architecture has useful reusable parts—workspace-scoped `ToolIntegration`, tool schemas, server-side validation, explicit approval, integration snapshots, execution steps, and audit events—but it is not yet a universal integration framework.

Recommended design: use a code-registered provider and capability manifest, a narrow connector protocol, a connection lifecycle service, backend-only credential references, shared HTTP/OAuth helpers, and one common execution adapter. Keep the workflow engine provider-neutral. Treat provider actions and triggers as versioned, typed capabilities and expose only capabilities whose connector implementation, granted permissions, live connection, workspace policy, and approval all match.

Build this in small groups. First make the integration boundary generic without changing the current Slack behavior; then add one low-risk, useful Google Workspace connector. Calendar event creation is a suitable first real external write, after a read-only connection check and isolated test calendar. Gmail should come later because message content and the scopes needed to read/send mail carry elevated privacy, review, and retention concerns. Google Workspace MCP is now an official option for some Workspace products, but it is a transport/integration choice—not a replacement for GEVAX's server-side authorization, validation, approval, audit, and credential policy. Google publishes a current list of generally available Workspace MCP servers and tool schemas. [Google Workspace MCP tools](https://developers.google.com/workspace/guides/mcp-server-tools)

**What is real today:** `workspace.task.create` and a Slack incoming-webhook send action are in local code.  
**What is not established:** a connected live Slack account, any Google/Microsoft/CRM/project provider connection, a generic OAuth manager, credential encryption/vault, universal marketplace, database schema readiness for multi-account integrations, or production security. The Phase 7 report explicitly says live Slack delivery and migration 0007 still need verification.

## 1. Current repository integration audit

| Area | Verified local implementation | Assessment |
|---|---|---|
| Runtime | Python/FastAPI service, Pydantic contracts, SQLAlchemy persistence, Alembic migrations, static HTML/JavaScript frontend | Existing stack is appropriate; keep it. |
| Internal AI | `google-genai` is used by the Gemini Live and workflow-generation modules | This is GEVAX's internal AI dependency. It is not an optional workflow tool in the action catalog. |
| First-party action | `workspace.task.create` in `src/gevax/services.py` | Real GEVAX database write; no outside provider needed. |
| External action | `slack.message.send` in the tool catalog and executor | Posts a text message via Slack Incoming Webhook. No Slack Web API read/search/edit/delete or event subscription support. |
| Slack adapter | `src/gevax/integrations.py` validates Slack webhook host/path, posts with a timeout and computes a fingerprint | Useful adapter seam, but functions and response types are Slack-specific. |
| Tool definitions | Static `TOOL_CATALOG` and `INTEGRATION_KEYS` in `services.py` | Action keys/config validation are hardcoded and must be moved behind registration before scaling. |
| Execution | `execute_workflow` branches on node kinds and calls Slack directly or creates a workspace task | One workflow engine exists; preserve it and replace provider-specific branching with dispatch through registered executors. |
| Integration persistence | `ToolIntegration` table: workspace, `tool_key`, display name, enabled flag, `credential_ref`, `config_json`, timestamps; unique workspace/tool key | Reuse this table. It currently models one tool configuration per workspace more than a provider account/connection lifecycle. |
| Approval | Approval stores `integration_snapshot_json`, alongside a workflow version binding; executor recomputes and compares integration snapshot | Strong reusable start. Snapshot currently represents a narrow integration state, not general account, permission, capability, or revision metadata. |
| Secrets | Slack webhook comes from backend `GEVAX_SLACK_WEBHOOK_URL`; DB stores an `env:` credential reference and non-secret channel label/fingerprint | URL is not returned by API. This is suitable for one local demo secret, not multi-account OAuth or a hosted multi-user product. There is no encrypted credential vault or KMS integration. |
| API/UI | Slack-specific connect/test/delete routes and fixed Slack integration panel; editor has Slack-specific action option and fields | The UI should render backend capability metadata. A fixed provider panel does not scale to the requested marketplace. |
| Monitoring | Request/application logs, monitoring summary, execution/step/audit rows | Extend these rather than adding an independent provider execution history. Sanitize provider data and secrets. |
| Development access | Authentication remains deferred under the project roadmap; application is intended for local development | Do not expose this unauthenticated mode publicly. Phase 9 must supply user identity and authorization before multi-user connections. |
| Database changes | Local migration 0007 adds approval integration snapshot support; Phase 7 report says it has not been confirmed applied to the configured database | No DB connection or migration was run during this review. Keep target DB status unconfirmed. |

### Slack coupling and reusable pieces

Provider-specific coupling is present in at least five places: catalog schemas, workflow validation, execution dispatch, API route paths, and static editor/integration UI. Slack also has dedicated environment configuration and a fixed webhook validator. These are understandable for the first connector, but every new provider would currently require another conditional branch and hand-built UI.

Reuse: the current `ToolIntegration` table (extend it), typed action input/output contracts, approval API flow, versioned workflows, workspace ownership context, idempotency/duplicate safeguards at execution level, execution history, and audit events. Preserve the existing Slack webhook as the first implementation of the new connector protocol. Incoming webhooks are deliberately limited: Slack documents that the webhook URL is a secret and cannot delete a posted message; richer operations use the Slack Web API. [Slack Incoming Webhooks](https://api.slack.com/messaging/webhooks)

## 2. Proposed architecture

```mermaid
flowchart LR
  UI[Integration marketplace and workflow editor] --> API[FastAPI routes]
  API --> POL[Workspace policy and authorization]
  API --> CONN[Connection lifecycle service]
  API --> CAT[Provider and capability registry]
  CAT --> MAN[Versioned provider manifests]
  CONN --> VAULT[Credential reference and secret provider]
  CONN --> DB[(Integration connections)]
  API --> WF[Workflow services]
  WF --> VAL[Server-side schema and graph validation]
  VAL --> AP[Approval bound to workflow and integration revisions]
  AP --> EX[Existing workflow execution engine]
  EX --> DISP[Common capability dispatcher]
  DISP --> REG[Connector registry]
  REG --> SL[Slack connector]
  REG --> GW[Google Workspace connector family]
  REG --> MS[Microsoft Graph connector]
  REG --> OTHER[Later CRM / PM / storage connectors]
  EX --> HIST[Execution steps, audit and metrics]
  HIST --> DB
  WH[Verified webhook receiver] --> INBOX[Deduplicated event inbox]
  INBOX --> TRIG[Trigger scheduler/dispatcher]
  TRIG --> WF
```

**Principle:** provider-specific logic belongs inside connectors; workflow validation, approval, dependency ordering, retries, execution status, audit, and UI contracts remain shared. Do not allow a model to choose arbitrary URLs, SQL, shell commands, or unregistered Python functions.

### Module boundaries

| Module | Owns | Must not own |
|---|---|---|
| Provider registry | Built-in manifests, connector versions, capability discovery and registration checks | User credentials or runtime connection rows |
| Connection service | Connect/disconnect/test/status, safe metadata, workspace ownership | Provider API operation semantics |
| Credential provider | Resolve a backend secret reference, decrypt/rotate using an approved key manager | Return or log raw secrets |
| Connector adapter | Provider API auth headers, request/response mapping, provider-specific errors | Workflow approval or direct database writes |
| Capability executor | Validate typed capability input, enforce policy, call connector, normalize output | Arbitrary outbound network access |
| Workflow engine | Graph order/conditions, approved snapshot check, step state, idempotency and history | Slack/Google/Microsoft conditional branches |
| Trigger ingress | Verify provider signature, deduplicate event, enqueue safe workflow candidate | Directly run consequential workflow actions on receipt |
| Marketplace API/UI | Display registered metadata and connection state from backend | Claim planned/unsupported capabilities are connected |

## 3. Connector and capability contracts

Use Pydantic models (or equivalent strict schemas) at the API/workflow boundary. Manifests are code-owned and versioned. A connector manifest can look like:

```python
class ProviderManifest(BaseModel):
    schema_version: Literal["v1"]
    provider_key: str                 # e.g. "google.calendar"
    display_name: str
    category: str
    description: str
    icon_key: str | None
    connector_version: str
    auth_methods: list[AuthMethod]
    capabilities: list[CapabilityManifest]
    documentation_url: AnyHttpUrl

class CapabilityManifest(BaseModel):
    key: str                          # e.g. "google.calendar.event.create"
    version: str
    kind: Literal["action", "trigger"]
    summary: str
    input_schema: dict[str, object]  # generated/published JSON Schema
    output_schema: dict[str, object]
    required_scopes: list[str]
    risk: Literal["read", "write", "destructive", "external_communication"]
    idempotency: Literal["safe", "provider_key", "not_safe"]
    timeout_seconds: int
    retry_policy: RetryPolicy
```

Runtime contract (language-neutral):

```text
Connector.describe() -> ProviderManifest
Connector.begin_authorization(context, redirect_uri) -> AuthorizationStart
Connector.finish_authorization(context, callback) -> ConnectionResult
Connector.test(connection, credential_provider) -> HealthResult
Connector.execute(capability_key, typed_input, execution_context) -> CapabilityResult
Connector.list_triggers(connection) -> TriggerManifest[]
Connector.revoke(connection, credential_provider) -> RevokeResult
```

`execution_context` carries a workspace ID, connection ID/revision, execution ID, step ID, trace/request ID, cancellation signal, deadline, idempotency key, approval snapshot ID, and credential resolver—not a raw token in workflow JSON. `CapabilityResult` has a typed `data` object, provider request ID, completion status, safe retry hint, and sanitized warning/error. Persist only the normalized fields needed by later steps, rather than arbitrary provider responses.

### Registry and discovery rules

1. Load only trusted, locally installed connector code at application startup. Never load executable connector code from DB rows or model output.
2. Require globally unique provider/capability keys; verify manifest schemas at startup and in tests.
3. A capability is offered only if its connector is installed, capability version is supported, connection is active, necessary scopes are granted, workspace policy permits it, and provider-specific prerequisites pass.
4. Backend `GET /v1/integrations/catalog` returns safe provider/action metadata and support state. Workflow `GET /v1/tools` can remain as a compatibility alias while returning dynamic action entries.
5. Store immutable manifest/capability versions in workflow versions. An upgrade cannot silently reinterpret an approved workflow.
6. Configuration and output JSON are schema-validated, size-limited, and redacted before persistence.

## 4. Workflow and approval integration

The existing graph format and executor should be preserved. Replace provider conditionals with dispatcher resolution by a stable capability key, for example `slack.message.send` or `google.calendar.event.create`. Each node contains capability key + manifest version + user-specified arguments. It contains a connection selector/reference only when a workspace has more than one eligible connection. It never contains OAuth tokens, webhook URLs, passwords, or arbitrary endpoint URLs.

At draft validation, return action schema, connection readiness, scope requirements, and any missing user input. At approval, show provider/account label, concrete target, message/data fields, permissions needed, risk/reversibility, and likely side effects. The signed/hashed approval snapshot should bind:

- Exact immutable workflow version and capability/connector versions.
- Connection IDs and material connection config revisions.
- Granted scope/permission set version and normalized destination/resource IDs.
- Normalized action parameters and target parameters.
- Workspace policy revision and risk classification.

Do not bind to raw secret values or token bytes; routine token refresh should not force re-approval if effective access and destination did not change. Revoke/re-authorize, scope changes, account changes, destination/config changes, manifest changes, or action argument changes should invalidate approval. A provider action's output is untrusted input to later steps and must conform to the declared output schema.

Workflow-level transactions cannot make several external providers atomic. If step 3 fails after steps 1–2 succeeded, record a **partial failure**, keep each successful external operation visible, stop later steps unless a declared recovery/compensation action is approved, and never imply rollback of external side effects. Make retry policy per action; do not automatically retry non-idempotent sends or creates without provider idempotency support or a deduplication key.

## 5. Database schema proposal (no migration created or applied)

Reuse existing `tool_integrations`; do not create a duplicate “integration registry” database table. Keep provider manifests in code. Gradually evolve the current row into a workspace connection record. The exact migration must be designed after checking actual configured DB revision and shape.

| Proposed logical entity | Why / relationships | Constraints and indexes |
|---|---|---|
| `tool_integrations` (evolve existing) | One installed provider connection per workspace/provider/external account. Referenced by workflow node selection, approval snapshot and execution step. Existing row already has workspace ownership and safe config fields. | Add `provider_key`, connector version, external account ID/label, auth type, lifecycle status, granted scopes JSON, `config_revision`, health timestamp, sanitized last error. Unique `(workspace_id, provider_key, external_account_id)`; index `(workspace_id, status, provider_key)`. Preserve existing `tool_key` during a staged migration/backfill, then deprecate only after compatibility. |
| `integration_credentials` or vault references | Credential metadata linked to connection; actual secret material should preferably live in managed Secret Manager/KMS-backed vault, not a plaintext DB JSON field. | `integration_id` FK; credential kind/version/key ID, expiry/refresh metadata, revoked timestamp. No secret in list/get APIs. Index by integration and expiry. If secret material ever resides in PostgreSQL, use envelope encryption, key rotation, access audit, and authenticated encryption; design separately before implementation. |
| `integration_webhook_subscriptions` | Provider webhook registrations associated with connection and trigger; stores subscription ID, renewal expiry and verification secret reference. | Unique `(integration_id, provider_subscription_id)`; index renewal due/status; signature secret reference only. |
| `integration_event_inbox` | Durable inbound event dedupe/verification before trigger starts. | Unique `(integration_id, provider_event_id)`; index `(workspace_id, received_at, processing_status)`; payload minimized and TTL/retention policy. |
| Existing `executions` / `execution_steps` / `audit_events` | Continue to record outcome, retries, provider request ID and sanitized error. Add attempt/idempotency metadata only where current models lack it. | Unique idempotency key within the relevant workspace/action scope; indexes by workspace/status/time and execution/sequence. Do not persist raw access tokens or unrestricted provider payloads. |

### Migration/rollback strategy

- Use additive Alembic revisions: new nullable columns, then application compatibility, backfill from existing Slack `tool_key`/`config_json`, then constraints/indexes after checking data. No `DROP TABLE`, reset, or destructive rewrite.
- Do not treat local head as configured database revision. Before implementation, inspect `alembic current`, compare actual PostgreSQL schema to model metadata, and back up/export required records. Do not apply pending migrations until the user explicitly approves the reviewed migration plan.
- Keep rollback viable during rollout: application must read old and new representations while backfill is in progress; downgrade only drops new optional columns/tables after confirming no active data depends on them. Secret rotation/revocation cannot be undone by a database downgrade, so credential lifecycle has its own recovery plan.
- Add workspace FKs and indexes with the existing ownership model; choose `RESTRICT` for deleting a provider connection with workflow/execution evidence, and explicit soft-disconnect/revoke for normal use. Cascade deletion should not erase audit history unintentionally.

## 6. OAuth and credential security design

### Now, before Phase 9

- Keep the current app local-only. Do not expose unauthenticated development mode publicly. Bind provider connections to the configured development workspace context and permit only local test accounts.
- Keep current Slack webhook in backend `.env`; do not move secrets into static JS, workflow definitions, `config_json`, error messages, or logs. `.env` stays ignored.
- Use a backend credential interface (`CredentialResolver`) now so connectors do not read environment variables directly. The first Slack resolver can resolve its existing environment reference.
- For real OAuth work, use authorization-code flow with server-side code exchange, a short-lived one-use `state` tied to workspace/connection intent, exact redirect allowlist, PKCE where supported/appropriate, strict callback host validation, least privilege, and encrypted token storage. Google requires server code to verify returned `state`; offline access is how a web server can receive refresh tokens. [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server)
- Never log authorization headers, callback codes, refresh tokens, webhook URLs, or provider response bodies by default. Redact query strings and body fields; persist provider request IDs and sanitized errors only.
- Admin/explicit approval remains necessary for connection setup and writes. Phase 9 identity is required before supporting multiple real users/workspaces or a public deployment.

### Before production or multi-user use

- Choose and document an external secret manager/KMS. Store only a reference in PostgreSQL where practical. If encrypted token blobs are stored in PostgreSQL, use envelope encryption with versioned keys, rotation, audit access, and tested recovery; do not invent ad-hoc encryption.
- Complete Phase 9 authentication, workspace membership/role policy, CSRF defenses for browser OAuth initiation/callback, per-user connection visibility, admin/consent controls, rate limiting, and public deployment review.
- Use provider account isolation: OAuth connection must identify the authorized provider principal and prevent cross-workspace credential reuse. A workspace switch never changes a connection's owner silently.
- Support refresh/revocation as provider-specific behavior. A local “Disconnect” must revoke remotely when supported, otherwise clearly report that the user must revoke it at the provider.
- Implement credential rotation, expiry/reauthorization status, token-refresh locking, and failure handling. Multiple worker instances require shared state/locks rather than process-local locks.
- Do not retain Gmail/Drive content beyond workflow need; define data minimization, retention, user deletion, and audit policies before those connectors ship. Google classifies Gmail scopes by sensitivity; read/send scopes can require sensitive or restricted scope verification, and restricted-scope server storage/transmission can require a security assessment. [Gmail OAuth scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)

## 7. Google ecosystem integration matrix

Google Workspace APIs require a Cloud project, enabled APIs, OAuth consent/configuration, and scopes appropriate to each operation. API enablement and billing/quota requirements vary by product and project; no “free” entitlement should be assumed. Google documents enabling APIs and the project setup requirement. [Enable Google Workspace APIs](https://developers.google.com/workspace/guides/enable-apis)

| Product | Useful GEVAX capabilities | Auth / setup at implementation time | Complexity / caveat |
|---|---|---|---|
| [Gmail API](https://developers.google.com/workspace/gmail/api/guides) | Search/read messages, labels, draft/send (separately gated) | Google OAuth; request narrow Gmail scopes; Google Cloud project + Gmail API; consent verification may apply | **High.** Restricted scopes and message privacy/retention burden. Start with metadata/read-only if viable; send needs explicit target/content approval. |
| [Calendar API](https://developers.google.com/workspace/calendar/api/guides/overview) | Read/search events, free/busy where permitted, create/update event | OAuth Calendar scopes; Cloud project + Calendar API | **Medium.** Clarify timezone, attendees, notifications and calendar target; creation is a useful first write connector. |
| [Drive API](https://developers.google.com/workspace/drive/api/guides/about-sdk) | Search/list metadata, read/download eligible files, create/update/trash with distinct permissions | OAuth Drive scopes; Cloud project + Drive API | **Medium-high.** File ownership/shared drives, content parsing, permissions, and export limits matter. |
| [Docs API](https://developers.google.com/workspace/docs/api/how-tos/documents) | Read document structure; create/update document content | OAuth Docs and often Drive permissions; enable APIs | **Medium.** Content is structured; batch update indices and document sharing behavior require careful mapping. |
| [Sheets API](https://developers.google.com/workspace/sheets/api/guides/values) | Read ranges, append/update values, create/update sheets | OAuth Sheets and Drive scopes as needed | **Medium.** Range/formula validation and duplicate append prevention are important. |
| [Slides API](https://developers.google.com/workspace/slides/api) | Read/create/edit presentations | OAuth Slides + Drive scopes; enable APIs | **Medium.** Presentation shape/position schemas are richer than plain text; constrain initial actions. |
| [Forms API](https://developers.google.com/workspace/forms/api/guides) | Create/edit forms and inspect responses where API permits | OAuth; enable Forms API; scopes and response methods vary | **Medium-high.** Do not imply every response-management or publishing operation is exposed. |
| [Tasks API](https://developers.google.com/workspace/tasks/reference/rest) | List/create/update/complete tasks | OAuth Tasks scopes; enable Tasks API or Workspace MCP service as selected | **Low-medium.** Good early connector; distinguish personal tasks from workspace/project task systems. |
| [People API](https://developers.google.com/people) | Profile lookup and search contacts/directory where allowed | OAuth People scopes; directory functions may require Workspace admin/account context | **Medium.** Sensitive personal data; legacy Contacts API assumptions should be avoided. |
| [Meet REST API](https://developers.google.com/workspace/meet/api/guides/overview) | Create/manage meeting spaces/conference data where API supports it | OAuth Meet scopes; Meet REST API and project setup | **Medium-high.** Not a substitute for full calendar scheduling; verify exact meeting operation and account eligibility. |
| [Google Cloud APIs](https://cloud.google.com/apis/docs/overview) | List/create/update specific project resources, IAM or service configuration only by explicit product design | Google Cloud IAM/service-account or OAuth user flow; enable each API; often organization/project roles | **High / high risk.** Admin/resource operations require narrow allowlisted endpoints, strong approval, audit, and possibly billing. Do not offer arbitrary Cloud API calls. |
| [Cloud Storage JSON API](https://docs.cloud.google.com/storage/docs/json_api) | List/get/upload/copy/delete objects and bucket metadata | Cloud IAM service identity or OAuth; enable Storage API; bucket IAM | **Medium-high.** Treat object paths as tenant data; delete is destructive; egress/storage charges may apply. |
| [BigQuery APIs](https://docs.cloud.google.com/bigquery/docs/reference/libraries-overview) | Query datasets, write rows/jobs, inspect metadata | OAuth or service account with dataset/project IAM; enable BigQuery API; billing/quota depends on usage | **High.** SQL query execution is a data exfiltration and cost risk; use parameterized, policy-limited query templates, never model-generated unrestricted SQL. |
| [Pub/Sub APIs](https://docs.cloud.google.com/pubsub/docs/reference/service_apis_overview) | Publish messages and later receive subscription events | Cloud service identity/IAM; enable Pub/Sub API; create topics/subscriptions | **High.** A robust trigger needs ack/dead-letter/replay semantics and message signature/identity controls. |
| [Cloud Run Admin API](https://docs.cloud.google.com/run/docs/reference/cloud-run-admin-api-overview) | Deploy/manage services or invoke authenticated service endpoints | Google Cloud IAM/service identity; enable Cloud Run API; project permissions and possibly billing | **High.** Deployment and IAM changes are consequential; later tier only. |
| [Maps Platform](https://developers.google.com/maps/documentation) | Geocoding, directions, places or maps-related API calls supported by enabled product | Google Cloud project/API key or OAuth depending API; API restrictions and billing account may apply | **Medium-high.** Product/endpoint-specific pricing and key restrictions; do not store a broadly unrestricted browser key. |
| [Gemini API](https://ai.google.dev/gemini-api/docs) | Internal intent/workflow/voice generation already uses `google-genai`; optionally expose named generation/summarization as a workflow action | Existing server-side Gemini API key for internal features; optional action must use explicit capability and separate quotas/approval | **Medium.** Avoid duplicate clients/credential configuration. Internal model calls are not a connected customer integration. Verify model availability and API-specific limits when implementing. |
| Other Google AI services | Only add named services with documented stable APIs and approved account access | Varies by service; Cloud project/IAM/billing may apply | **High / evaluate individually.** No generic “all Google AI” action. |

Google currently lists generally available MCP servers for Gmail, Drive, Docs, Sheets, Slides, Calendar, Chat, Tasks, and People. Some product tools and operations have user-confirmation behavior; Classroom and Universal Search are preview-only according to the current setup guide. These can be evaluated as a transport adapter after the core capability and approval contracts exist. [Google Workspace MCP setup/status](https://developers.google.com/workspace/guides/configure-mcp-servers) · [Google MCP tool schemas](https://developers.google.com/workspace/guides/mcp-server-tools)

## 8. Other provider integration matrix

This is a shortlist and complexity estimate, not a claim that these connectors exist. OAuth/API access, API features, pricing, rate limits, and account eligibility must be verified at connector selection time. Apply narrow scopes/permissions per action. Complexity: **Low**, **Medium**, **High**, or **Very high**.

| Provider / family | Candidate actions | Typical access pattern / requirements | Complexity and key limits |
|---|---|---|---|
| Slack | Current: send message via incoming webhook. Later: post/read/search/edit depending Slack Web API scopes; event subscriptions | Current webhook URL; broader operations require Slack app installation, OAuth scopes, bot/user token and event setup | **Current low; broader medium-high.** Webhook is one channel and cannot delete posted message; don't label it full Slack. [Slack docs](https://api.slack.com/messaging/webhooks) |
| Microsoft Teams | Send/read supported channel/chat messages, subscribe to selected events | Microsoft Graph/Teams app permissions, Entra app registration and tenant consent; exact Graph API/permission availability per operation | **High.** Tenant/admin consent and Teams resource-specific permission models; some endpoints have change/availability constraints. |
| Discord | Send bot messages, read permitted channel events, selected guild operations | Bot application/token and guild installation; OAuth2 scopes and bot permissions | **Medium.** Bot must be installed and granted access; personal self-bot behavior is not a valid integration model. |
| Telegram | Send messages, receive updates/webhooks, supported bot commands | Bot token from BotFather; webhook endpoint or long polling | **Low-medium.** Bot can only act where added/authorized; user consent and webhook verification/secret handling required. |
| WhatsApp Business Platform | Send/receive business messages, template messaging and delivery events | Meta business/app setup, WhatsApp Business account/phone, access token and webhook | **High.** Business verification, policy/template windows, per-message pricing and account eligibility must be checked. |
| Zoom | Create/manage meetings and read selected meeting data | Zoom app OAuth, account/user scopes; webhook subscriptions for events | **Medium-high.** Account plan/app type and admin scopes can constrain functions. |
| Microsoft Graph: Outlook/Mail/Calendar/Contacts | Read/send mail, calendar event operations, contacts | Entra registration + delegated or application Graph permissions; tenant admin consent may be needed | **High.** Mail scopes are sensitive; permission shape differs for delegated vs app access. Graph groups many services behind one token but permissions are not interchangeable. [Graph services](https://learn.microsoft.com/en-us/graph/overview) |
| Microsoft Graph: OneDrive/SharePoint/Word/Excel | File search/read/update; workbook read/write; document file operations | Same Graph connection; item/site permissions and delegated/app permissions | **High.** SharePoint site boundaries, file permissions, workbook session behavior and file formats require explicit mapping. |
| Salesforce | Search/read/create/update selected CRM objects | Salesforce external client app + OAuth, org instance and object-level permissions | **High.** Admin consent and org customization; API availability can depend on license/edition. Current Salesforce docs recommend external client apps because creating new connected apps is restricted as of Spring 2026. [Salesforce OAuth](https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/apexcode/intro_oauth_and_connected_apps.htm) |
| HubSpot | Search/create/update contacts, companies, deals, tickets | OAuth app/scopes for multi-user; private app token only for controlled single-account testing | **Medium-high.** CRM object schemas, account tier/features, privacy and recently versioned OAuth APIs need rechecking. |
| Zoho CRM / other CRM | Search, create, update records; notes/tasks | Vendor OAuth, region-specific accounts, module scopes | **High.** API domains, data centers, quotas, editions and custom fields vary. Select only after a concrete use case. |
| Jira | Search/create/update issues, comments, project metadata | Atlassian OAuth 2.0 3LO with scopes; user still needs Jira product permissions | **Medium-high.** OAuth scope alone does not grant Jira project access. [Jira scope docs](https://developer.atlassian.com/cloud/jira/platform/scopes-for-oauth-2-3lo-and-forge-apps/) |
| Trello | Create/update cards, lists and boards | Atlassian/Trello token or OAuth depending distribution; board membership | **Medium.** Personal tokens are not an adequate multi-user product connection. |
| Asana | Read/create/update tasks and projects | OAuth authorization code and explicit task/project scopes | **Medium.** Scope availability differs by endpoint; permissions should be limited to required operations. [Asana OAuth](https://developers.asana.com/docs/oauth) |
| ClickUp | Tasks, lists, spaces and comments | Personal token for personal testing; OAuth for user/workspace app | **Medium.** Personal-token route is not for marketplace; current token expiry behavior may change. [ClickUp auth](https://developer.clickup.com/docs/authentication) |
| Notion | Search/read pages and create/update pages/databases | Notion integration OAuth or internal integration token; user shares selected pages | **Medium.** Access is page-sharing scoped and data model differs from task tools; verify official API schema when selected. |
| Monday.com | Boards, items and updates | OAuth 2.1 app for users; API scopes | **Medium-high.** GraphQL API and board-specific custom columns make generic forms difficult. |
| Linear | Issues, projects, comments, webhooks | OAuth app or API key with workspace permissions | **Medium.** Workspace-specific access and event subscription lifecycle required. |
| GitHub | Issues, pull requests, repository metadata and workflow triggers | GitHub App installation tokens preferred for product distribution; repository permissions and webhooks | **Medium-high.** Avoid broad personal access tokens; writes affect source code/release systems and need elevated approval. |
| GitLab | Issues, merge requests, project metadata and CI status | OAuth or scoped project/group token; webhook signing secret | **Medium-high.** Plan, group policy, token scope and rate limits vary. |
| Bitbucket / CI/CD services | Repository/PR/pipeline reads and selected actions | Provider OAuth/app password/token per product; webhook signatures | **High.** Provider-specific project permissions and potentially build/deploy side effects. |
| Dropbox | Search/list/download/upload/update files | OAuth app and file scopes | **Medium.** File permissions, namespace, team vs personal accounts and content retention. |
| Box | Search/read/upload/update content and metadata | OAuth app + enterprise/user authorization | **Medium-high.** Enterprise policies, content classifications and shared file permissions. |
| OneDrive / Google Drive | See Microsoft Graph and Google Workspace rows | OAuth and provider permission scopes | **Medium-high.** Already represented by ecosystem rows; do not build duplicate generic file connectors. |
| Amazon S3 / object storage | List/get/put/copy/delete objects | IAM role/workload identity preferred; narrowly scoped bucket/prefix policy | **Medium-high.** Egress, storage and request costs; object deletion is destructive. Do not accept arbitrary bucket URLs from model output. |
| Airtable | Search/read/create/update records | OAuth or scoped personal access token; base/table access | **Medium.** User-defined fields and API limits; map fields dynamically but validate types. |
| Typeform | Read form definitions/responses, create supported responses only if available | OAuth/API token and webhook subscriptions | **Medium.** Treat response data as sensitive; verify operation availability rather than assuming answer submission API exists. |
| Calendly | Read events, manage invitee/scheduling data where supported | OAuth/API token, webhook subscriptions | **Medium.** Scheduling side effects, account plan/features, and attendee privacy. |
| DocuSign | Create/send envelopes, retrieve envelope status | OAuth JWT or authorization-code patterns and account consent; envelope-specific permissions | **High.** Legally consequential; explicit target/document/recipient review and account plan requirements. |
| Stripe | Read customers/payment status; create limited billing objects only after dedicated review | Restricted API keys or OAuth platform model; test mode before live | **Very high.** Financial side effects and PCI/privacy concerns; no live payment/write action in an early connector tier. |
| PostgreSQL / MySQL | Read/write a narrow, declared schema | Per-database service credential or workload identity; network allowlist and DB grants | **Very high.** Never allow arbitrary model-generated SQL. Use predeclared parameterized queries, read-only default, limits, schema allowlist, query timeout, row caps and explicit write approvals. |
| Supabase / Firebase | Data reads/writes, storage, selected events | User OAuth/service-role key or Firebase service account; per-project scopes/rules | **High.** Service-role credentials bypass normal row-level policies; keep server-side and scope per workspace/project. Prefer explicit data actions over generic admin clients. |
| Generic REST API | Calls to a curated, workspace-admin-configured API definition | Per-connection OAuth/API key/mTLS where supported; allowlisted origins and operation schemas | **High.** Do not expose arbitrary URL/method/body actions to the model; SSRF protections, schemas, DNS/IP validation, egress controls and response limits required. |
| Generic webhooks | Outgoing signed HTTP event or provider-specific trigger receiver | Destination allowlist, HMAC secret ref, TLS, provider signature verification | **Medium-high.** A webhook is a transport pattern, not a connector with full resource operations; inbound must verify signatures/replay windows and dedupe event IDs. |
| MCP servers | Use external server tool lists via a controlled client adapter | Provider OAuth/token flow and server-specific scopes; pin endpoint and server identity | **Medium-high.** MCP standardizes tool transport/schema discovery but does not establish trust, safe permissions, or approval. GEVAX still validates, gates, logs, and binds approval to a tool version. |
| Custom connector SDK | Add new provider adapters conforming to GEVAX contracts | Internal package/plugin registration, signed/versioned deployment artifact | **High.** Keep executable connectors trusted and deployed with GEVAX; no unreviewed runtime code upload. |

## 9. Marketplace design

The marketplace should be a dynamic view of the backend catalog—not a manually maintained list of aspirational integrations. Suggested categories: Productivity, Communication, CRM, Project Management, Developer Tools, Storage, Data, and Custom/MCP. Support text search, category filters, provider details, docs link, exact implemented actions/triggers, auth type, required scopes, permission/risk badge, connection/test state, last checked, recent sanitized activity, and connect/reconnect/disconnect controls.

Represent separate state dimensions so “available” is not confused with “connected”:

| Catalog support | Connection state | Meaning |
|---|---|---|
| Planned | Not applicable | Design candidate only; no connect/action control. |
| Implemented | Not connected | Adapter exists; user has not authorized/configured a workspace connection. |
| Implemented | Connected / needs reauthorization / expired / error / disconnected | Adapter exists; show exact connection health and available capabilities only. |
| Unsupported capability | Any | Provider is present but that operation is not implemented, not granted, or unavailable for this account; do not expose it as runnable. |

Backend endpoints to plan (not implemented by this document):

- `GET /v1/integrations/catalog` — registered providers and capability manifests, versioned and safe.
- `GET /v1/integrations/connections` — current workspace connections, sanitized.
- `POST /v1/integrations/{provider}/authorize` and provider callback — OAuth start/finish; callback bound to one-use state.
- `POST /v1/integrations/{connection_id}/test` — constrained health check, with provider call effects stated.
- `POST /v1/integrations/{connection_id}/reauthorize` — start new consent for requested scopes.
- `DELETE /v1/integrations/{connection_id}` — disable, revoke if supported, preserve audit evidence.
- `GET /v1/integrations/{connection_id}/activity` — scoped, redacted connection and execution activity.
- `GET /v1/tools` — dynamic compatibility endpoint for executable capabilities.

All endpoints need strict workspace scoping and authorization. Do not send client secret, access token, refresh token, webhook URL, or raw OAuth error response to the browser.

## 10. Implementation priorities and roadmap

1. **Foundation (first implementation slice):** characterize current Slack behavior with tests; add typed provider/capability manifests and registry; adapt the existing Slack webhook to the common connector interface; replace hardcoded executor branches with common dispatcher; retain existing routes/UI temporarily as compatibility wrappers. No new provider yet.
2. **Connection lifecycle and secret boundary:** add credential resolver interface, connection statuses/revisions, safe metadata, health timestamps, and provider-error normalization. Keep local Slack URL from env. Design KMS/vault and OAuth state handling before adding OAuth secrets; do not pretend env vars support multi-account connections.
3. **First Google connector:** Google Calendar, initially a read-only `list/search` capability and health check; then event create/update only after approval snapshot, target/timezone validation, idempotency, and test calendar verification work. Or instead, Google Tasks can be the lower-complexity first write if its use case fits; decide one service only.
4. **Google Workspace group:** Drive metadata/read, Sheets append/update, Docs create/update, then Gmail metadata/read. Defer Gmail send/read body until scope, verification, retention and data minimization are reviewed. Add one connector and its real-service smoke test at a time.
5. **Communication:** evolve Slack from webhook-only to selected Slack Web API scopes if there is a real read/search need; then Teams/Telegram or Discord depending intended demo. Each needs its own consent/credential/webhook lifecycle.
6. **Microsoft 365:** one Microsoft Graph connection supporting narrowly selected Outlook Calendar or OneDrive actions, then expand to Excel/SharePoint/Teams after tenant-consent and permission behavior is verified.
7. **CRM / project tools:** implement one chosen CRM and one chosen PM tool based on a real demo workflow; test sandbox accounts first. Avoid simultaneous Salesforce+HubSpot+Zoho and Jira+Trello+Asana scaffolding.
8. **Universal connectivity:** only after access controls and egress policy, add constrained generic REST/webhook actions, DB adapters with predeclared query definitions, and optional MCP adapter. No arbitrary URL or SQL tool.
9. **Marketplace maturity:** dynamic UI, connection management, scope visibility, activity and reauthorization; multi-user visibility/ownership depends on Phase 9.

### Complexity estimates

| Deliverable | Relative effort | Why |
|---|---:|---|
| Registry + common capability executor + preserve Slack | Medium | Refactor validation/dispatch/UI contracts while preserving existing behavior and approvals. |
| Provider connections/status + credential resolver | Medium | Generalize current single env secret, connection lifecycle, and workspace references. |
| OAuth authorization-code framework | High | State/CSRF, redirects, token exchange, refresh, revoke, scope deltas, encrypted persistence and tests. |
| Calendar or Tasks initial connector | Medium | Narrow OAuth API and a small typed action set. |
| Gmail read/send connector | High | Sensitive/restricted scopes, verification, data handling and high-consequence communication. |
| Webhook event framework | High | Provider signature verification, event inbox, subscription renewal, dedupe, asynchronous queues. |
| Generic REST/DB/MCP adapters | High to very high | SSRF/data-exfiltration controls, schema governance and untrusted third-party tool metadata. |
| Production marketplace / multi-user connections | Very high before Phase 9 | Requires full identity, membership, secrets, consent, audit and public-facing security foundations. |

These are relative engineering estimates, not calendar promises.

## 11. Beginner account setup approach

No account is required for this architecture review. Do not create all provider accounts now. When the first connector is approved, use a one-provider setup checklist and stop after the test call:

1. Confirm the exact operation and target account (for example, create an event in a dedicated test calendar).
2. Open the official provider developer portal and create/select the project/application.
3. Enable only the API used by the selected connector.
4. Set a local/development OAuth consent configuration and exact callback URL.
5. Request only the minimum read/write scopes required for that operation.
6. Generate OAuth client credentials or API token as the provider requires; keep them local/backend-only in `.env` or an approved secret store, never in the browser or chat.
7. Verify configuration by checking only whether the setting is loaded, without printing its value.
8. Connect a test account, call a read-only health/check operation, then execute one approved test action.
9. Record provider request IDs and sanitized results; revoke test credentials if setup is abandoned.

Google's Cloud docs explain enabling Workspace APIs in a project; its current product MCP guides list available Workspace MCP servers and per-tool OAuth scopes. OAuth setup details should be generated for the selected connector rather than copied wholesale for every API. [Enable APIs](https://developers.google.com/workspace/guides/enable-apis) · [OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server) · [Workspace MCP setup](https://developers.google.com/workspace/guides/configure-mcp-servers)

Before any paid API, Cloud resource, WhatsApp Business, Stripe, or plan-gated provider setup, check the current official pricing/plan requirements for the selected action. This review creates no billable resources.

## 12. Testing and verification standard

Every connector release should have four layers; mocked tests never count as live provider verification.

| Layer | Test examples | Evidence label |
|---|---|---|
| Contract/unit | Manifest uniqueness/versioning; input/output JSON Schema; missing/extra fields; permission mapping; normalized response; safe error mapping | Automated, mocked/local |
| HTTP adapter | Mocked 2xx/4xx/401/403/404/429/5xx, timeout, TLS/network error, malformed JSON, `Retry-After`, token refresh and revocation | Automated, mocked provider |
| Workflow/security integration | Approval snapshot; changed connection/scope invalidates approval; duplicate/idempotency; partial failure; cancel/deadline; workspace isolation; secret redaction; webhook signature/replay; request size/egress rules | Automated, local test DB/mock provider |
| Real provider smoke | Dedicated test account/tenant; connection status; least-privilege scope; one real read and one explicitly approved write; verify external result and revoke/disconnect | Manual or automated live service; report provider, test date, account type, and exact operations |

Negative cases required before enabling a capability: missing config, invalid/expired credential, denied scope, wrong workspace, timeout, rate limit, provider outage, malformed response, invalid destination/ID, duplicate execution, approval changed after connection update, OAuth `state` mismatch, callback replay, bad webhook signature, stale webhook subscription, and sanitized error logging.

Metrics/logs: provider key, capability key/version, connection ID (non-secret), workspace ID, execution/step ID, latency, response status class, retry count, provider request ID, health transition, and outcome. Exclude OAuth query/code, bearer headers, tokens, webhook URLs, full email/file content, and unbounded provider payloads. Set retention limits for both database execution data and application logs.

## 13. Known limitations and risks

- The Slack integration is only outbound Incoming Webhook. The current local code has not been live-verified against Slack in this review; the Phase 7 report says it has not yet been verified.
- No connector registry, OAuth lifecycle, multi-account connection model, encrypted credential store, token refresh/revoke service, webhook subscription/event inbox, provider marketplace, or generic REST/DB/MCP connector exists today.
- Current Slack editor routes and execution branch make additions repetitive until generalized. Keep Slack operational while refactoring.
- `ToolIntegration` currently has a single `(workspace_id, tool_key)` uniqueness shape and is not yet a general multi-account provider connection model.
- Existing approval snapshot is a good start but needs connection revision, capability version, granted permission state, and normalized target/parameters as multi-provider semantics are introduced.
- Workflows that span external systems cannot promise atomic rollback. A failed run may have completed earlier side effects; log each step and require explicit recovery/compensation.
- Google Workspace API scopes, OAuth verification, account type, Cloud billing, product quotas, and MCP availability differ by service and may change. For example, Gmail scope verification requirements vary with data accessed. No implementation should promise availability based on a broad provider logo.
- Microsoft Graph requires operation-specific permissions and may require admin consent; one Graph connection does not grant access to every M365 service. [Microsoft Graph overview](https://learn.microsoft.com/en-us/graph/overview)
- OAuth and provider pricing/requirements change. Re-check official documentation before account setup and build, especially Salesforce's current external-client-app guidance and app creation rules. [Salesforce OAuth guidance](https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/apexcode/intro_oauth_and_connected_apps.htm)
- Authentication is postponed until Phase 9. A development-only single-user integration model is not a production security boundary; do not publish this app or share a public URL before Phase 9 security work.
- No actual PostgreSQL schema diff was run. Local Alembic revision 0007 is not evidence of target database migration state.

## 14. Recommended next implementation step

After approval, implement **only the shared registry/connector boundary and adapt the existing Slack webhook without changing its user-visible behavior**. Add contract tests that prove action discovery, parameter validation, safe execution dispatch, secret redaction, approval invalidation, and Slack errors through the common interface. Preserve the current workspace task action. Do not apply migration 0007 or introduce new database tables in that first slice unless a reviewed schema comparison proves it is necessary.

After that slice passes, choose exactly one first Google operation and create its setup instructions, migration proposal (if needed), security review, and real-service test plan. Google Calendar read-only then create-on-test-calendar is a reasonable candidate; Google Tasks is a lower-complexity alternative. Make that connector choice with the user before requesting account setup. No provider should be marked connected until a real test call succeeds.

## 15. Acceptance checklist for this architecture review

- [x] Existing provider implementation and coupling reviewed from local code/docs.
- [x] Slack and Gemini internal-vs-optional-action boundary described.
- [x] Provider-independent registry, connector, capability, execution, and approval design proposed.
- [x] Google and broader ecosystem provider matrices included with relative effort and caveats.
- [x] Marketplace, OAuth/secrets, DB/migration, testing, roadmap and pre-Phase-9 security limitations documented.
- [x] Migration 0007 status preserved as unconfirmed; no DB migration applied.
- [x] No external accounts or credentials requested/created.
- [x] No connector implementation or Phase 8 work started.

## Current integration status and Phase 7B recommendation

**Audit date:** 2026-11-30. This addendum checks the current local source and focused integration tests. It does not connect to provider accounts or the database, call external provider APIs, change schema, create credentials, or enable billing.

> **Status update:** This section records the pre-Phase-7B audit. For the current credential vault, OAuth state/PKCE services, Google token lifecycle code, local migration proposal and latest test results, see [GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md](GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md). That report supersedes the missing-vault/OAuth-core statements below. The HTTP callback/API and executable Google capabilities are still missing.

### Implemented capabilities

The shared provider registry, capability manifests, connector protocol, dispatcher, and credential resolver are now implemented in `src/gevax/integration_framework.py`. The registry refuses planned providers that claim executable capabilities, so catalog entries do not imply that an integration works. The executable capabilities currently registered are:

| Provider | Capability | What it actually does | Current credential/connection model |
|---|---|---|---|
| `gevax.workspace` | `workspace.task.create` | Creates a GEVAX workspace task using the application database. | Workspace-scoped first-party action; no provider credential. |
| `slack` | `slack.message.send` | Sends one text message to the destination selected for a Slack Incoming Webhook. | One backend environment secret, `GEVAX_SLACK_WEBHOOK_URL`; the database keeps an `env:` reference and non-secret display/configuration metadata. |

The provider catalog also lists Google Calendar, Gmail, Drive, Microsoft Graph, GitHub, Jira, and Notion as **planned** entries without executable capabilities. Google Docs is a roadmap candidate, not a current catalog connector. None of those entries can currently be dispatched as a real integration action.

The Slack webhook is a development connector, not a connected Slack account or general Slack API. It cannot read/search messages, inspect users/channels, subscribe to events, edit or delete messages, or serve multiple independently authorized Slack accounts. Slack documents that webhook URLs are secrets, are tied to a chosen destination, and do not provide general message management ([Incoming Webhooks](https://api.slack.com/messaging/webhooks)). A failed webhook operation is recorded as a failure; it is not converted to success or retried as if safe.

The registry and execution path reuse workspace ownership, strict request/response schemas, approval-bound workflow/integration snapshots, execution step history, and audit records. Existing `ToolIntegration` rows now hold connection metadata, and the separate Phase 7B vault stores encrypted credentials with a workspace-bound foreign key. OAuth state/PKCE and Google token exchange/refresh/revoke services are implemented but not exposed through HTTP routes. There is still no connection UI, live Google API connector, or multi-account-per-provider model. The backend environment variable remains only the legacy Slack webhook credential.

The frontend remains static HTML/JavaScript. The final premium redesign and React/node-editor direction remain deferred; this roadmap does not authorize a framework migration. Authentication is also still deferred to Phase 9. Keep the application on local development access and do not expose it publicly.

### Verification evidence and boundaries

Focused automated tests were run on 2026-11-30:

```text
.\.venv\Scripts\python.exe -m pytest tests/test_integration_framework.py tests/test_integrations.py -q
25 passed in 2.69s
```

These are local automated tests, including mocked adapter behavior. They establish contracts and local behavior; they are not a live Slack delivery test. No Slack webhook was configured or invoked during this audit. No Google/Microsoft/other provider test was performed. No database revision/schema inspection was performed for this addendum. The repository has unrelated pre-existing uncommitted source, migration, and documentation changes; this task adds documentation only and preserves them.

### Required connection architecture before provider expansion

Implement and separately review a connection foundation before adding OAuth-backed providers:

1. **Connection identity:** workspace, provider, external account identity/label, lifecycle status, connection owner/context, granted scopes, health timestamps, and a monotonically changing configuration/permission revision. Keep provider account connections distinct from GEVAX user authentication; before Phase 9, allow initiation only in the local single-user development context.
2. **Secret storage:** persist only ciphertext or a secret-manager reference. Use authenticated encryption with a versioned key identifier and nonce, and keep encryption keys outside PostgreSQL, source control, workflow JSON, browser storage, and logs. Define key rotation and credential revocation. For local development, use an ignored environment file for the master-key input; a future hosted deployment requires a managed key/secret service and Phase 9 access controls. Do not treat a plain environment variable as permanent multi-account credential storage.
3. **OAuth lifecycle:** use a backend authorization-code flow, exact registered redirect URI, high-entropy one-time state bound to the initiating workspace/context, short expiry and replay rejection, PKCE where provider-supported, minimum scopes, server-side code exchange, secure offline-token handling, expiry tracking, refresh, revocation, disconnect, and re-consent when scopes change. Never put access/refresh tokens in `localStorage` or return them in API responses.
4. **Safe dispatch:** a capability is discoverable only when it is implemented, enabled for that workspace, backed by a healthy connection whose granted scopes satisfy the manifest, and validated by the server. Bind approval to the capability version, connection/configuration revision, exact input/target, and workflow version; material changes invalidate approval.
5. **Observability:** record provider/capability, connection/workspace/execution identifiers, latency, status class, sanitized provider request ID, retries, and health transitions. Redact OAuth codes, tokens, webhook URLs, authorization headers, and sensitive payloads.

Migration 0009 now contains the additive schema proposal for these tables and metadata. Do not apply it as part of this roadmap update. Local migration head and remote Supabase revision must be checked independently before any apply; local uncommitted migrations do not establish remote schema state.

### Provider sequence

| Order | Provider/slice | Scope | Why / gate |
|---|---|---|---|
| 0 | Secure workspace connection foundation | Connection lifecycle, encrypted secret boundary, OAuth state/PKCE, scope/health/revoke, redaction, audits, approval revision binding. | Must precede OAuth providers; schema/migration design requires separate review. No public deployment while auth is deferred. |
| 1 | Google Calendar read-only pilot | List/search events from a dedicated test calendar; no create/update/delete initially. | Demonstrates OAuth and useful workflow context with lower consequence than writing or sending. Recheck Google policy, quota, and account setup immediately before implementation. |
| 2 | Google Calendar approved writes | Create/update an event in a test calendar; postpone delete. | Only after read-only connection, scope checks, workflow approval binding, and external-result verification work. |
| 3 | Slack OAuth send | Initially `chat:write` and an explicitly selected test channel; keep webhook as a labeled legacy local option. | Adds per-workspace authorization. Request read/history/search permissions only for a specific demonstrated workflow. Slack `search:read` is user-token-only and documented as legacy; do not request it as a default scope. |
| 4 | Gmail | Start with narrow metadata/search or draft operations; sending requires explicit approval. | Email contents and send actions have higher privacy and consequence, and may require sensitive/restricted scope review. |
| 5 | Drive/Docs, then one selected project tool | Read/search metadata before writes; select GitHub, Microsoft Graph, Notion, or Jira based on an actual demo workflow. | Avoid implementing a broad provider suite at once. Confirm account/tenant consent, API availability, and free-tier limits for the exact action. |

This sequence is a recommendation, not permission to connect an account. The secure credential and OAuth service foundation is now implemented; the next code slice should define local-only OAuth start/callback routes and connection UI after reviewing callback behavior, PKCE client-type compatibility, audit actor propagation, and the migration/schema proposal. Only then should a read-only Calendar connector be added and tested against a dedicated account. No remote migration or external OAuth was performed.

### Google OAuth and Calendar setup requirements (for a later approved pilot)

No account or credential setup is needed now. When the Calendar pilot is approved, the user will create/select a Google Cloud project, enable only the Calendar API, configure the OAuth consent screen as External and add the test Google account as a test user while in Testing mode, create an OAuth client of type Web application, and register the exact local callback URL supplied by the implementation. Never ask for the client secret in chat; configure it locally in the ignored environment file or approved secret store and verify only that it is loaded.

Start with the narrow event-read scope `https://www.googleapis.com/auth/calendar.events.readonly`; request `calendar.calendarlist.readonly` only if the implementation genuinely needs to enumerate calendars. Do not request the broader `calendar` scope for read-only work. A later write pilot needs a new explicit scope and user consent. Google's OAuth documentation describes server-side authorization-code flow, offline access for refresh tokens, state validation, and secure refresh-token handling ([OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server); [Calendar scopes](https://developers.google.com/workspace/calendar/api/auth)). Current Google OAuth guidance states that refresh tokens issued to external apps in Testing mode for scopes beyond basic profile/email can expire after seven days; plan for reauthorization during testing ([OAuth 2.0 overview](https://developers.google.com/identity/protocols/oauth2)).

Google currently documents a no-cost Standard API tier with default quotas and no billing account/card requirement for that tier. Do not enable a paid/scaled tier; verify the exact project's quota page before testing and stop if an operation requires billing. Quotas differ by API and can change ([Workspace quota and pricing](https://developers.google.com/workspace/guides/quota-pricing); [Calendar API quotas](https://developers.google.com/workspace/calendar/api/guides/quotas)). The Calendar quota guide also announces that, beginning **2027-02-01**, AI agents or similar tools accessing Workspace data must use Google Workspace MCP servers or Google Workspace CLI. Since that date is in the near future, the architecture choice for a Calendar REST connector must be rechecked before implementation; do not assume the REST route remains suitable indefinitely.

Google Workspace does not require introducing a separate weather/news API merely for the voice agent to answer current-information questions; search grounding is a separate Gemini feature and must be audited/configured independently from workflow-provider connections. Search grounding does not grant GEVAX arbitrary internet access or permission to call arbitrary external APIs.

### Capability contract and test gate

Each executable action must be code-registered and versioned with provider key, capability key/version, strict input and output schema, required scopes/permissions, connection requirements, result/error normalization, timeout/retry/idempotency policy, approval requirement, and audit fields. The model may select only from this server-provided set; it cannot invent tools or bypass the dispatcher. Never expose a planned capability as executable.

Before enabling any provider capability, add automated local/mocked tests for manifest/schema validation; missing/extra/invalid inputs; missing, expired, insufficient-scope, and wrong-workspace credentials; OAuth state mismatch/replay and PKCE; token encryption/redaction; refresh and revocation; connection health; timeout/429/5xx/malformed responses; safe retry and idempotency; approval invalidation after connection/permission changes; audit events; and disconnect. Label these tests as mocked. Then, after manual setup and explicit confirmation, perform a small live test against a dedicated test account and report exact read/write operations separately from automated results.

### Official documentation checked

Official pages were retrieved on **2026-11-30**. Requirements and quotas should be rechecked when setup begins because provider policies can change.

- [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server) — authorization-code flow, redirect URI, offline access and refresh-token handling.
- [Google OAuth 2.0 overview](https://developers.google.com/identity/protocols/oauth2) — consent/testing mode and refresh-token test limitation.
- [Google Calendar API authorization scopes](https://developers.google.com/workspace/calendar/api/auth) — Calendar scope choices.
- [Google Workspace quota and pricing](https://developers.google.com/workspace/guides/quota-pricing) and [Calendar API quotas](https://developers.google.com/workspace/calendar/api/guides/quotas) — default quota/billing and the announced 2027 agent access policy.
- [Slack OAuth installation](https://docs.slack.dev/authentication/installing-with-oauth/) and [Slack scope reference](https://api.slack.com/scopes/chat:write) — OAuth installation and send permission.
- [Slack Incoming Webhooks](https://api.slack.com/messaging/webhooks) — limits and webhook secret handling.
