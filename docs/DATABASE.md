# Database design

SQLAlchemy 2 models use UUID string primary keys, UTC timestamps, foreign keys, workspace ownership and explicit indexes. SQLite supports local work; PostgreSQL is the deployment target. Schema revision `0002_backend_foundation` is the current head. Revision `0001_initial` was already applied before this phase and is intentionally left unchanged; all later schema changes use new Alembic revisions.

```mermaid
erDiagram
  WORKSPACES ||--o{ USERS : contains
  WORKSPACES ||--o{ AGENTS : owns
  WORKSPACES ||--o{ VOICE_SESSIONS : owns
  USERS ||--o{ VOICE_SESSIONS : starts
  VOICE_SESSIONS ||--o{ CONVERSATION_MESSAGES : contains
  WORKSPACES ||--o{ KNOWLEDGE_DOCUMENTS : owns
  USERS ||--o{ KNOWLEDGE_DOCUMENTS : ingests
  WORKSPACES ||--o{ WORKFLOWS : owns
  USERS ||--o{ WORKFLOWS : authors
  AGENTS o|--o{ WORKFLOWS : configures
  WORKFLOWS ||--o{ WORKFLOW_NODES : contains
  WORKFLOWS ||--o{ WORKFLOW_CONNECTIONS : connects
  WORKFLOWS ||--o{ WORKFLOW_VERSIONS : snapshots
  USERS o|--o{ WORKFLOW_VERSIONS : authors
  WORKFLOWS ||--o{ APPROVAL_REQUESTS : requests
  WORKFLOW_VERSIONS o|--o{ APPROVAL_REQUESTS : freezes
  USERS ||--o{ APPROVAL_REQUESTS : requests
  USERS o|--o{ APPROVAL_REQUESTS : reviews
  APPROVAL_REQUESTS ||--o| EXECUTIONS : authorizes
  WORKFLOWS ||--o{ EXECUTIONS : executes
  WORKFLOW_VERSIONS o|--o{ EXECUTIONS : executes_snapshot
  USERS ||--o{ EXECUTIONS : starts
  EXECUTIONS ||--o{ EXECUTION_STEPS : records
  WORKSPACES ||--o{ TOOL_INTEGRATIONS : configures
  WORKSPACES ||--o{ AUDIT_EVENTS : records
  USERS o|--o{ AUDIT_EVENTS : acts
  WORKSPACES ||--o{ WORKSPACE_TASKS : contains
  USERS ||--o{ WORKSPACE_TASKS : creates
  EXECUTIONS o|--o{ WORKSPACE_TASKS : produces
```

## Tables

| Table | Main keys and constraints | Indexes/relationships | Retention notes |
|---|---|---|---|
| `workspaces` | PK `id`; unique display name is intentionally not required | parent of all workspace-owned rows | Keep while owned records exist |
| `users` | PK; FK workspace; unique `(workspace_id,email)`; role check | indexed by workspace through FK uniqueness | disable before deletion if audit attribution needed |
| `agents` | PK; FK workspace; bounded name/instructions | workspace index | delete/retire policy needed |
| `workflow_versions` | PK; FKs workspace/workflow/optional author; unique `(workflow_id,revision)`; revision >= 1 | composite workspace/workflow/revision index | immutable definitions referenced by approvals/executions |
| `voice_sessions` | PK; FK workspace/user; status and ended time | workspace/user indexes | session TTL not implemented |
| `conversation_messages` | PK; FK workspace/session; role check | workspace/session indexes | opt-in only; production TTL/deletion needed |
| `knowledge_documents` | PK; FK workspace/owner; content hash | workspace index | text is stored; retention and delete endpoint pending |
| `workflows` | PK; FK workspace/owner/optional agent; revision/schema version/JSON definition | composite workspace/status/updated index | preserve approved execution definitions for audit |
| `workflow_nodes` | PK; FK workspace/workflow; unique `(workflow_id,node_key)` | workspace and workflow indexes | cascade with workflow |
| `workflow_connections` | PK; FK workspace/workflow; unique graph edge | workspace and workflow indexes | cascade with workflow |
| `approval_requests` | PK; FKs workspace/workflow/requester/optional reviewer | workspace/workflow indexes | retain actor and reviewed time |
| `executions` | PK; FKs workspace/workflow/approval/user; unique approval | workspace/status/created index | production TTL/export policy required |
| `execution_steps` | PK; FKs workspace/execution; ordered sequence | workspace/execution indexes | redact input/output before external tools |
| `tool_integrations` | PK; FK workspace; unique `(workspace_id,tool_key)` | workspace index; `credential_ref` only | credentials belong in a secret store |
| `audit_events` | PK; FK workspace/optional actor; action/resource fields | workspace index | immutable retention policy needed |
| `workspace_tasks` | PK; FK workspace/user/optional source execution | workspace index | actual local demo side effect |

## Isolation and migration requirements

Every tenant-owned table includes `workspace_id`. Services must always scope resource queries by the principal's workspace; this is enforced for implemented routes and covered by tests. Workflow connections also have composite foreign keys to nodes in the same workflow; deleting nodes cascades their edges. Approval/execution references to workflow snapshots use `RESTRICT`, preserving reviewed definitions. SQLite foreign-key enforcement is enabled by the application; PostgreSQL constraints are authoritative. The optional PostgreSQL integration suite compares tables, columns, PKs, unique constraints, FKs and indexes and exercises rollback/constraint behavior. Do not persist raw audio. Store transcript text only on explicit message persistence calls.

Workspace memberships are intentionally deferred to Phase 9; current users directly reference one workspace. Existing backend role checks remain in the API while the local feature-development path resolves the seeded owner from the database. Document chunks and embeddings are not present: current knowledge search is lexical and stored document text is the source. Add chunk/embedding tables alongside a selected retrieval implementation in a later phase.

