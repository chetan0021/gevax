# GEVAX system architecture — Phases 2 and 3

## Status and implementation boundary

Phase 1 verified that the supplied GitHub repository is empty. This architecture therefore establishes a new foundation inside the provided workspace; there was no existing framework, behavior, or data to preserve. The backend foundation is Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 and Alembic, with SQLite for local development and PostgreSQL as the deployment target.

Implemented now: versioned request/response schemas; signed bearer tokens and local password verification; workspace-scoped persistence; migration baseline; API, validation, approval, allowlisted tool execution and execution history; lexical knowledge lookup; OpenAPI; tests.

Phase 3 now includes a local browser voice UI and a server-to-server Gemini Live WebSocket adapter. The real provider path still requires a local API key and has not yet been exercised against Google. Production identity federation, document file parser/vector index, and third-party service connectors remain unimplemented.

## Architecture diagram

```mermaid
flowchart LR
  UI[Frontend / visual editor boundary] --> API[FastAPI versioned API]
  API --> AUTH[Bearer auth + workspace policy]
  API --> SVC[Application services]
  SVC --> VM[Voice session manager]
  SVC --> CTX[Conversation context manager]
  VM --> LIVE[Gemini Live gateway]
  SVC --> AGENT[Agent orchestration boundary]
  AGENT --> RETR[Knowledge retrieval]
  AGENT --> GEN[Workflow generation]
  GEN --> VALID[Workflow validator]
  VALID --> EDIT[Editable workflow contract]
  EDIT --> APPROVAL[Approval service]
  APPROVAL --> EXEC[Workflow execution engine]
  EXEC --> REG[Allowlisted tool registry]
  REG --> TASK[Workspace task tool: implemented]
  REG -. future adapters .-> EXT[External integrations]
  SVC --> DB[(SQLAlchemy persistence)]
  EXEC --> HIST[Execution/audit records]
  HIST --> DB
```

## Module contracts

Contracts are JSON, versioned with `schema_version: "v1"`, and reject unknown fields. The development single-user context supplies the seeded local owner without a login UI; otherwise protected `/v1` paths use the existing signed bearer token dependencies. The frontend may render/edit the `nodes` and `connections` returned by workflow routes; the backend revalidates the submitted definition before approval and execution. See [API contract](API.md).

### 1. Frontend application layer

- **Responsibility:** capture microphone audio, show conversation/session status, play voice responses, and provide the browser workflow editor for saved drafts, approvals and execution history. The local interface is static HTML/JavaScript served by FastAPI.
- **Inputs → outputs:** microphone/text and API responses → `WorkflowCreate`, approval, and execution requests.
- **Contract:** voice REST `/v1` JSON plus same-origin WebSocket for PCM and text events; future editor uses `WorkflowOut` and treats server validation as authoritative.
- **Dependencies:** browser microphone/AudioWorklet/WebSocket support, backend API, local development context.
- **Errors:** auth expiry, 4xx validation/policy errors, network/provider disconnect.
- **Security:** no Gemini long-lived keys in browser; use backend ephemeral token issuance if direct Live transport is selected; display tool arguments and approval state before execution.
- **Tests:** static demo route, mocked audio/transcript/interruption stream, session fallback and reconnect behavior; real browser/device evaluation pending.

### 2. Backend API layer

- **Responsibility:** HTTP routing, validation, auth dependencies, error mapping, CORS, request IDs, health and OpenAPI.
- **Inputs → outputs:** validated HTTP requests → versioned contracts and service results.
- **Contract:** FastAPI OpenAPI at `/openapi.json`, docs at `/docs`; error envelope `{ "error": { "code", "message" } }` for domain errors.
- **Dependencies:** services, auth, SQLAlchemy session dependency.
- **Errors:** 401/403/404/409/422/503 and sanitized 500s.
- **Security:** no business logic in route handlers; bounded body fields; no request body or secret logging.
- **Tests:** unauthenticated, malformed, invalid and tenant-isolation API tests.

### 3. Authentication and authorization layer

- **Responsibility:** signed expiring HMAC bearer tokens, active-user lookup, workspace binding, and admin-role check.
- **Inputs → outputs:** token → verified `Principal(user_id, workspace_id, role)`.
- **Contract:** `POST /v1/auth/dev-token` accepts email/password only in development; protected routes require `Authorization: Bearer …`.
- **Dependencies:** user table, `GEVAX_AUTH_SECRET`, password scrypt.
- **Errors:** invalid/expired/stale token 401; wrong role 403.
- **Security:** secrets from environment; compare signatures/passwords with constant time; no email-only token minting. Production SSO/OIDC is not integrated; do not deploy until it is.
- **Tests:** valid/invalid password, signature tampering, expiration, disabled users, stale role/workspace, role policy.

### 4. Gemini Live communication layer

- **Responsibility:** gateway owns a server-side Google GenAI SDK Live connection, audio/text transcriptions, interruption events, session resumption, and provider errors.
- **Inputs → outputs:** browser 16 kHz mono PCM → Live API; Live transcripts and 24 kHz output PCM → same-origin browser WebSocket.
- **Contract:** `POST /v1/voice-sessions` creates metadata; `/v1/voice-sessions/{id}/live` carries bidirectional streams. The model is `gemini-3.8-live`, API version `v1beta`.
- **Dependencies:** `google-genai` Python SDK and backend-only `GEVAX_GEMINI_API_KEY`.
- **Errors:** missing credentials emit a typed WebSocket error without contacting Google; provider/session failures are sanitized and mark the local session failed.
- **Security:** long-lived API key server-side; ephemeral tokens for direct browser connections; validate all tool calls independently.
- **Tests:** fake gateway protocol tests exercise PCM flow, transcripts, interrupted event, and error without a provider call. Real audio, VAD, quality, and quota tests are pending local key confirmation.

### 5. Voice session manager

- **Responsibility:** own session lifecycle, user/workspace ownership, resumable Live handles, and final transcript persistence. Raw audio is never stored.
- **Inputs → outputs:** locale and development owner context or bearer principal → persisted session and same-origin live stream.
- **Contract:** `POST /v1/voice-sessions`, `GET .../messages`, WebSocket `.../live`, `POST .../end`.
- **Dependencies:** local single-user development context or existing bearer principal, DB, Gemini gateway.
- **Errors:** not found/wrong owner, inactive session, provider errors.
- **Security:** session ownership/workspace checks; server-held Gemini key; same-origin WebSocket; transient audio; only final transcripts persist.
- **Tests:** session ownership, cross-user denial, lifecycle and no-audio-storage contract.

### 6. Conversation context manager

- **Responsibility:** use the Live session's in-memory context and bounded persisted transcript history when a provider session must restart after a rejected resumption handle. Knowledge retrieval is not yet injected into voice prompts.
- **Inputs → outputs:** final transcript turns scoped to the current voice session → bounded replay context on reconnect.
- **Contract:** ordered `ConversationMessage.sequence` and `GET /v1/voice-sessions/{id}/messages`.
- **Dependencies:** session manager, knowledge retrieval, selected model context limits.
- **Errors:** absent session, oversized input, expired/trimmed context.
- **Security:** minimize retention; do not include credentials or raw audio; redact before logs.
- **Tests:** truncation, role ordering, tenant isolation and opt-in persistence.

### 7. AI agent orchestration layer

- **Responsibility:** coordinate intent clarification, retrieval, planning and proposed tool steps. This is an integration boundary only; no LLM planner is connected.
- **Inputs → outputs:** user intent and permitted context → proposed workflow contract.
- **Contract:** future `WorkflowCreate` structured output, validated by server before use.
- **Dependencies:** Gemini text/live adapter, context and retrieval services, workflow generator.
- **Errors:** ambiguous intent, provider errors, invalid/unsafe tool arguments.
- **Security:** model output is untrusted data; allowlist tools; no model-proposed direct execution.
- **Tests:** fake model responses including malformed, unknown-tool and prompt-injection cases.

### 8. Knowledge ingestion and retrieval layer

- **Responsibility:** persist explicitly supplied text with a content hash and source URI, then perform workspace-scoped lexical lookup. File parsing and semantic embeddings are not implemented.
- **Inputs → outputs:** title/text/source → `KnowledgeDocument`; query → matching metadata/citations.
- **Contract:** `POST /v1/knowledge/documents`, `GET /v1/knowledge/search?q=…`.
- **Dependencies:** SQLAlchemy DB; future parser/index adapter.
- **Errors:** invalid/oversized input, unavailable DB, no match (empty result).
- **Security:** workspace isolation; no arbitrary URL fetching; caller supplies extracted text; avoid storing sensitive documents without explicit policy.
- **Tests:** hash stability, query isolation, empty result, invalid sizes and source provenance.

### 9. Workflow generation engine

- **Responsibility:** map a user/agent proposal to `WorkflowCreate`. Current API accepts a user-authored graph; model generation is not wired.
- **Inputs → outputs:** name, nodes and connections → persisted draft workflow revision.
- **Contract:** `POST /v1/workflows`; graph node key/kind/config and connections.
- **Dependencies:** orchestration boundary and contract schemas.
- **Errors:** invalid fields, unknown agent, duplicate graph keys.
- **Security:** no instructions execute during generation; tenant-bound agent lookup; strict request schemas.
- **Tests:** schema constraints, ownership, serialization round-trip and invalid agent.

### 10. Workflow validation engine

- **Responsibility:** ensure graph references are valid, acyclic, unique and use registered tool kinds with acceptable arguments; produce topological execution order.
- **Inputs → outputs:** workflow definition → `valid`, issue list and ordered node keys.
- **Contract:** `POST /v1/workflows/validate`; validation also runs before approval and execution.
- **Dependencies:** tool registry, workflow schema.
- **Errors:** dangling/self edges, cycles, duplicate keys, unsupported tools, invalid config.
- **Security:** server-side validation is authoritative even if client validates.
- **Tests:** valid DAG, cycle, dangling edge, duplicate key, unknown kind, missing/extra config fields.

### 11. Visual workflow editor integration boundary

- **Responsibility:** render editable triggers, typed inputs, action/condition nodes, labeled branches, connections, version history, validation, approval, and run history.
- **Inputs → outputs:** saved `WorkflowOut` plus editor fields → `WorkflowUpdate` and a new immutable version.
- **Contract:** stable node `key`/`kind`/`config`, connection `source`/`target`/optional `when`, expected revision, validation report.
- **Dependencies:** workflow contracts, version/validation, approvals and execution APIs.
- **Errors:** stale revision, invalid graph/config, missing integration or required value.
- **Security:** UI state is not authorization; backend ownership, validation and approvals are authoritative.
- **Tests:** edit/version history, branch validation, approval preview state, stale edits and execution history APIs.

### 12. Approval management layer

- **Responsibility:** bind explicit approve/deny decision to an immutable workflow version and persist reviewer/decision audit data.
- **Inputs → outputs:** valid workflow → approval request; reviewer decision → approved/denied state.
- **Contract:** `POST /v1/workflows/{id}/approvals`, then `POST /v1/approvals/{id}/decision`.
- **Dependencies:** workflow validator, auth role policy, audit events.
- **Errors:** invalid workflow 422, missing request 404, requester self-approval 403.
- **Security:** admin reviewer required; requester cannot self-approve except explicit loopback-only development single-user mode; edits invalidate old requests.
- **Tests:** pending→approved/denied/invalidated, version mismatch, production self-review rejection, non-admin and cross-workspace denial.

### 13. Workflow execution engine

- **Responsibility:** revalidate the approved version, execute allowlisted actions and condition branches in deterministic topological order, and persist accurate step outcomes.
- **Inputs → outputs:** workflow ID plus approved request → execution and step records.
- **Contract:** `POST /v1/workflows/{id}/executions?approval_id=…`; one execution per approval.
- **Dependencies:** validator, tool registry, persistence, approval service.
- **Errors:** missing approval 403; prior execution 409; invalid graph 422; unavailable action rejected; failed step stops later steps and marks execution failed.
- **Security:** no unapproved side effects; transaction scoped to workspace; only registered tool dispatch.
- **Tests:** successful task creation, selected/skipped condition branch, denied/invalidated approval, duplicate run, failed action, step order and tenant boundaries.

### 14. Tool and integration registry

- **Responsibility:** expose allowlisted tool contracts and dispatch by stable tool key. `workspace.task.create` is currently executable; third-party connectors are not.
- **Inputs → outputs:** validated config and execution context → bounded result object.
- **Contract:** `GET /v1/tools`; node config validated against registry key and schema.
- **Dependencies:** application services; future adapter-specific secrets referenced by `credential_ref` only.
- **Errors:** unsupported tool, invalid args, adapter unavailable/rate limited.
- **Security:** no arbitrary Python, shell, URL, SQL or code-execution tool; never persist credentials in `config_json`.
- **Tests:** allowlist, schema rejection, workspace task persistence, adapter errors and secret redaction.

### 15. Execution history and monitoring

- **Responsibility:** persist execution status, ordered step input/output, sanitized error summary, audit transitions; expose scoped lookup.
- **Inputs → outputs:** execution events → `Execution`, `ExecutionStep`, `AuditEvent` and API status.
- **Contract:** execution create/get routes; `X-Request-ID` is returned and included in structured server logs.
- **Dependencies:** executor, DB, Python logging.
- **Errors:** storage outage, missing execution, failed step.
- **Security:** no prompt/audio/key logging; step input/output must be redacted as connectors grow; workspace isolation.
- **Tests:** status transitions, error sanitization, request ID, retention cleanup and isolation.

### 16. Database and persistence layer

- **Responsibility:** SQLAlchemy models, sessions, workspace-scoped records and Alembic schema migrations.
- **Inputs → outputs:** typed model operations → relational rows with UUID primary keys and UTC timestamps.
- **Contract:** migration revision `0001_initial`; `GEVAX_DATABASE_URL`; `/readyz` checks DB connectivity.
- **Dependencies:** SQLite locally, PostgreSQL/psycopg in deployment.
- **Errors:** unavailable DB, integrity errors, migration mismatch.
- **Security:** foreign keys, unique constraints, hashed passwords, no API credentials in tables; filter by workspace in service query.
- **Tests:** connection, migration up/down, FK/unique constraints, timestamps and tenant isolation.

## End-to-end data flow

```mermaid
sequenceDiagram
  actor User
  participant UI as Local browser demo
  participant Voice as Voice/session manager
  participant Live as Gemini Live gateway
  participant Agent as Agent orchestrator (boundary)
  participant RAG as Knowledge retrieval
  participant Gen as Workflow generation
  participant Val as Validator
  participant API as Approval/API
  participant Exec as Execution engine
  participant Tool as Tool registry
  participant DB as Database
  User->>UI: Speak instruction
  UI->>Voice: Capture PCM (transient; no audio persistence)
  Voice->>Live: Stream transient 16 kHz PCM through backend
  Live-->>Voice: 24 kHz PCM, transcripts, interruption/resumption events
  Voice->>DB: Persist final transcript and resume handle
  Voice-->>UI: Stream PCM and transcript/status events
  UI-->>User: Play speech; stop queued playback after interruption
  Note over Agent,Gen: Voice-to-workflow planning remains future work
  Agent->>RAG: Retrieve workspace-scoped text and citations
  RAG-->>Agent: Relevant source metadata and excerpts
  Agent->>Gen: Intent + context
  Gen-->>Val: Structured proposed graph
  Val-->>UI: Valid graph and editable representation
  User->>UI: Review and submit approval request
  UI->>API: Request approval
  API->>DB: Persist pending approval
  User->>UI: Separate admin reviewer approves/denies
  UI->>API: Record decision
  API->>DB: Record reviewer and decision
  UI->>Exec: Execute approved workflow
  Exec->>Val: Revalidate graph
  Exec->>Tool: Dispatch allowlisted tool
  Tool->>DB: Create workspace task (real side effect)
  Tool-->>Exec: Result
  Exec->>DB: Persist execution/step/audit logs
  Exec-->>UI: Status and result
  UI-->>User: Text response
```

## Module dependency diagram

```mermaid
flowchart TD
  Routes[API routes] --> Auth[Auth policy]
  Routes --> Services[Business services]
  Services --> Contracts[Versioned contracts]
  Services --> Models[Persistence models]
  Services --> Context[Conversation context]
  Services --> Retrieval[Knowledge retrieval]
  Services --> Generator[Workflow generator]
  Generator --> Agent[Agent orchestration]
  Agent --> Live[Gemini Live adapter]
  Services --> Validator[Workflow validator]
  Validator --> Registry[Tool registry]
  Services --> Approval[Approval manager]
  Services --> Executor[Execution engine]
  Executor --> Validator
  Executor --> Registry
  Executor --> Models
  Models --> DB[(Database)]
  Routes --> OpenAPI[FastAPI OpenAPI]
```

## Data and retention policy

- Audio bytes are transient and are not part of request contracts or database schema.
- Live audio is transient. Only final provider transcriptions are persisted as conversation messages; the explicit message endpoint also remains available. Sensitive-data retention/deletion policy must be approved before production.
- Knowledge text is persisted for retrieval. Current scaffold has no TTL/retention worker; production must add configurable retention and deletion before handling regulated/private corpora.
- Execution history is retained as durable audit data for the demo; production needs workspace-level retention, export/deletion policy, redaction, and a scheduled cleanup job. Logs must not duplicate transcript or secret content.
- External credentials are represented only by references; secret storage/provider has not been selected.

## Current implementation update — 2026-11-30

This architecture document records the earlier foundation and contains historical statements that have since changed. The current code now also includes structured workflow generation and editing, approval-bound execution, a provider registry with Slack Incoming Webhooks, optional search and weather tools, and local document extraction/chunking/semantic retrieval. See the current [PS1 knowledge intelligence report](GEVAX_PS1_KNOWLEDGE_INTELLIGENCE.md) and phase reports for verified scope and limitations. The repository remains a FastAPI/SQLAlchemy backend with a static HTML/JavaScript frontend; no React application has been introduced.

The current integration audit, capability inventory, OAuth/credential gaps, official provider setup requirements, and recommended Phase 7B connection-foundation milestone are documented in [GEVAX_UNIVERSAL_INTEGRATION_ARCHITECTURE.md](GEVAX_UNIVERSAL_INTEGRATION_ARCHITECTURE.md#current-integration-status-and-phase-7b-recommendation). Planned providers in that document remain non-executable until their real connector and connection lifecycle are implemented and tested.

The secure connection manager and its un-applied migration proposal are documented in [GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md](GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md). Its OAuth/Google operations are backend service code only; there is no connection UI or callback endpoint yet.

### Deferred final frontend direction

The premium visual redesign is explicitly deferred until functional APIs, workflow execution, integrations, knowledge retrieval, and voice behavior have been validated. Preserve the v0 generation strategy for that later stage. The intended identity is a true-black, cinematic interface with dark indigo, violet, blue, cyan, teal, and selective magenta iridescence. Its signature voice element is an organic glossy 3D blob whose idle, listening, thinking, speaking, interrupted, reconnecting, and error states follow actual application/audio state. Evaluate Three.js / React Three Fiber and a WebGL fallback only in that later stage; do not add those dependencies now. The primary workflow editor remains a 2D node editor, with React Flow / `@xyflow/react` to be evaluated against the existing workflow contracts. Any animation must reflect actual backend status. Use v0 for visual generation, then review and adapt its output while preserving the existing APIs and application shell.

