# GEVAX API contract (v1)

Base prefix: `/v1`. JSON contracts carry `schema_version: "v1"`, reject unknown keys, and are served through `/openapi.json` and `/docs`.

## Shared authorization and errors

Except health checks, development token issuance, and the explicit local single-user development shortcut, routes require `Authorization: Bearer <signed-token>`. Every query and mutation is workspace-scoped from the authenticated database-backed principal. Approval decisions additionally require `owner`/`admin`; requester self-approval returns 403 except in loopback-only development single-user mode, where the UI requires a separate explicit confirmation. Production identity federation is not implemented. Single-user mode is development-only, loopback-only, and uses an active seeded user.

Domain error envelope: `{ "error": { "code": "...", "message": "..." } }`. FastAPI/Pydantic request validation errors use its standard 422 response. Common errors: 401 missing/invalid/expired token, 403 policy/tenant denied, 404 absent resource, 409 approval already consumed, 422 invalid request/workflow, 503 provider unavailable. Do not expose stack traces or secrets.

## Endpoints

| Method and URL | Authentication | Request | Response | Authorization / errors |
|---|---|---|---|---|
| `GET /healthz` | None | None | service status/version | Liveness only; 200 |
| `GET /readyz` | None | None | DB ready status | DB failure yields 500; readiness check, not liveness |
| `POST /v1/auth/dev-token` | None; development only | `{schema_version,email,password}` | `{schema_version,access_token,token_type,expires_in}` | Existing active user/password required; disabled outside development (404); bad credentials 401 |
| `GET /v1/agents` | Bearer | None | `AgentOut[]` | Current workspace only |
| `POST /v1/agents` | Bearer | `{schema_version,name,instructions,config?}` | `AgentOut` (201) | Creates in current workspace; 422 invalid fields |
| `POST /v1/voice-sessions` | Development single-user context or Bearer | `{schema_version,locale}` | `{schema_version,id,status,provider,model}` (201) | Creates a persisted session; provider is `gemini_live`; actual provider connection starts on WebSocket |
| `POST /v1/voice-sessions/{id}/end` | Development single-user context or Bearer | None | `{schema_version,id,status}` | Only owning user and workspace; ends local session metadata |
| `POST /v1/voice-sessions/{id}/messages` | Development single-user context or Bearer | `{schema_version,role,text,metadata}` | `{schema_version,id,voice_session_id,role,text}` (201) | Session must belong to caller and workspace; explicit text persistence; 404 otherwise |
| `GET /v1/voice-sessions/{id}/messages` | Development single-user context or Bearer | None | `MessageOut[]` ordered by sequence | Only owning user and workspace; stored transcript history |
| `WS /v1/voice-sessions/{id}/live` | Development single-user context or Bearer header | Binary PCM frames; JSON control messages | Binary PCM output; JSON transcript/status/error events | Same-origin; checks session ownership/workspace; raw audio stays in memory; missing key emits `gemini_not_configured` then closes |
| `POST /v1/knowledge/documents` | Bearer | `{schema_version,title,content_text,source_uri?}` | `{schema_version,id,title,status,source_uri}` (201) | Workspace-scoped; content max 200,000 characters; stores text/hash |
| `GET /v1/knowledge/search?q=…` | Bearer | Query length 2–120 | `KnowledgeDocumentOut[]` | Workspace-scoped lexical lookup, at most 10; may return empty |
| `POST /v1/workflows/generate` | Development single-user context or Bearer | `{schema_version,source_text?,voice_session_id?,turns?,agent_id?,workflow_id?,expected_revision?}` | Clarification response or validated saved `WorkflowOut` draft | Workspace-scoped voice transcript/agent/knowledge; unsupported or incomplete requests are not saved; 404 absent resource, 409 stale refinement, 422 invalid request, 502/503 model unavailable |
| `GET /v1/tools` | Bearer | None | `ToolOut[]` | Lists currently allowlisted tools |
| `POST /v1/workflows/validate` | Bearer | `WorkflowCreate` | `{schema_version,valid,issues,execution_order}` | Pure validation; no persistence or side effects |
| `POST /v1/workflows` | Bearer | `WorkflowCreate` | `WorkflowOut` (201) | Agent reference, if supplied, must belong to workspace |
| `GET /v1/workflows` | Bearer | None | `WorkflowOut[]` | Current workspace only; limited to latest 100 |
| `GET /v1/workflows/{workflow_id}` | Bearer | None | `WorkflowOut` | Current workspace only; 404 if absent/outside workspace |
| `GET /v1/workflows/{workflow_id}/versions` | Bearer | None | `WorkflowVersionOut[]` with definition, validation, change summary, author and timestamp | Current workspace only; immutable snapshots ordered by revision |
| `PATCH /v1/workflows/{workflow_id}` | Bearer | `WorkflowUpdate` including expected revision and optional `change_note` | `WorkflowOut` | Workspace-scoped; every save creates an immutable version and invalidates pending/approved requests; stale revision 409 |
| `POST /v1/workflows/{workflow_id}/approvals` | Bearer | `{schema_version,comment?}` | `ApprovalOut` (201) | Validates workflow and records `pending`; no execution |
| `GET /v1/approvals` | Bearer | None | `ApprovalOut[]` | Admin/owner only; current workspace |
| `POST /v1/approvals/{approval_id}/decision` | Bearer | `{schema_version,decision:approve\|deny,comment?}` | `ApprovalOut` with exact `workflow_version_id` | Admin/owner only; self-review denied except explicit development single-user mode; version mismatch invalidates request |
| `POST /v1/workflows/{workflow_id}/executions?approval_id=…` | Bearer | Query approval ID | `ExecutionOut` (201) | Valid approved request required; one execution per approval; 403/409/422 |
| `GET /v1/executions/{execution_id}` | Bearer | None | `ExecutionOut` | Current workspace only; 404 if absent/outside workspace |
| `GET /v1/workflows/{workflow_id}/executions` | Bearer | None | Latest 50 `ExecutionOut[]` with ordered step logs | Current workspace only; 404 if workflow absent/outside workspace |
| `GET /v1/tasks` | Bearer | None | `TaskOut[]` | Lists first-party tasks in current workspace |

## Core payloads

### Workflow create/edit

```json
{
  "schema_version": "v1",
  "name": "Create a follow-up task",
  "description": "A task generated from a user instruction",
  "agent_id": null,
  "nodes": [
    {"key": "create_task", "kind": "workspace.task.create",
     "config": {"title": "Call customer", "description": "Confirm delivery window"}}
  ],
  "connections": []
}
```

Workflow definitions may also carry a typed optional trigger, typed input definitions, condition notes, dependencies, expected outputs, failure handling, required integrations, and execution requirements. Connections may add `when: "true"|"false"` when their source is a `workflow.condition` node. Condition nodes support `equals`, `not_equals`, `contains`, `greater_than`, `less_than`, `is_empty`, and `is_not_empty` against a declared input value; both branches must be connected. Input values are checked against their declared type; condition notes are non-empty, single-line strings. `POST /v1/workflows/generate` uses existing JSON-backed workflow/version records, asks follow-up questions when needed, and saves only after schema and action allowlist validation. `turns` may contain a bounded clarification exchange (`role` is `user` or `assistant`). For voice, pass an owned `voice_session_id`; the backend retrieves only that caller's saved transcript. For refinement, provide both `workflow_id` and `expected_revision` to create a new immutable revision. The generation endpoint does not invoke the workflow execution service.

Known executable node: `workspace.task.create`. Its successful execution creates a persistent task row in the authenticated workspace. `workflow.condition` is an in-process branch node and does not call an external system. Unknown kinds, cyclic graphs, dangling/invalid branch connections, required inputs without values, missing task title, or extra node config are rejected before approval and rechecked before execution. Each approval links to an immutable `WorkflowVersion`; a material edit writes a new revision and marks pending/approved prior requests invalidated. The unique approval constraint prevents a second run. This engine currently has no external connector actions, background cancellation, or automatic retry.

### Execution result

```json
{
  "schema_version": "v1",
  "id": "uuid",
  "workflow_id": "uuid",
  "status": "succeeded",
  "steps": [{"node_key": "create_task", "status": "succeeded", "output": {"task_id": "uuid"}}]
}
```

## Live voice WebSocket protocol

The local browser page opens the WebSocket after microphone permission and session creation. It sends 16 kHz, mono, signed 16-bit little-endian PCM binary chunks. JSON control messages support `{"type":"audio_stream_end"}` and `{"type":"stop"}`. Gemini audio is returned as binary 24 kHz, mono, signed 16-bit PCM. JSON events include `session`, `transcript` (role/text/final), `interrupted`, `turn_complete`, and `error`. Final transcripts are persisted automatically in the live session, and the browser clears queued playback after an interruption. See the Phase 3 report for exact capabilities and provider documentation references.

## Frontend compatibility

The voice page is static HTML/JavaScript served from the FastAPI app; no Node build or login screen is required. Workflow editor clients should derive types from `/openapi.json` or maintain generated clients against the committed v1 schemas. `WorkflowOut.nodes` and `.connections` are the editor boundary; preserve `key` values during edits and submit the full graph for server validation. API contracts do not expose credential values. Browser microphone/device testing still requires a user-controlled browser and configured Gemini credential.

