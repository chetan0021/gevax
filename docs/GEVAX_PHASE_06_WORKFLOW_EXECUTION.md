# GEVAX Phase 6 — Workflow Editor, Approval, and Execution

**Status:** Implemented for the first-party workspace-task action. No third-party connector is configured.

## What changed

- The FastAPI-served browser page now includes a visual editor for workflow name/description, trigger, typed inputs, task/condition nodes, and directed connections. It can validate, save, load, inspect versions, restore an older snapshot as a new version, request approval, review/deny, run, and inspect execution history.
- The main page exposes direct navigation to voice, draft generation, the visual editor, and workspace tasks. The editor can be opened before generating a draft, and a workspace-task list makes successful execution results visible on the page.
- Every edit uses the expected revision and creates an immutable `WorkflowVersion`. Each version stores its definition, author, timestamp, revision, and validation report. The `0004_phase6_version_validation` migration adds validation metadata and labeled connection branches. `0005_execution_step_timestamps` adds per-step timestamps. `0006_workflow_version_changes` records field/node/connection deltas and an optional author change note.
- Approval rows point to one exact version. The review panel presents that snapshot's trigger, actions, parameters, outputs, external systems, and persistence consequences. A saved edit invalidates the previous pending and approved requests. The executor also requires the current revision to match the approved snapshot.
- Execution revalidates server-side, follows deterministic topological order, evaluates supported condition branches, creates real `workspace.task.create` rows in the current workspace, and records succeeded/failed/skipped steps and start/end times. An approval can be executed once.
- Loopback-only development single-user mode allows the one local owner to make an explicit approval after a separate browser confirmation. Outside that mode, the admin/owner reviewer must differ from the requester.

## Data path

```mermaid
flowchart LR
  EDIT[Visual editor] --> VALID[Server validation]
  VALID --> SAVE[Immutable workflow version]
  SAVE --> REVIEW[Review exact version and effects]
  REVIEW --> APPROVE[Approval request]
  APPROVE --> RUN[Explicit run request]
  RUN --> GRAPH[Topological executor]
  GRAPH --> COND[Condition evaluator]
  GRAPH --> TASK[workspace.task.create]
  TASK --> DB[(Workspace task table)]
  GRAPH --> LOG[(Execution and step history)]
```

## Supported nodes and conditions

| Kind | What it does | Effect |
|---|---|---|
| `workspace.task.create` | Creates a task using its reviewed title and description | Adds a persistent row to this GEVAX workspace |
| `workflow.condition` | Compares a declared input value with a configured value | Selects the outgoing `when: "true"` or `when: "false"` branch; no external call |

Condition operators: `equals`, `not_equals`, `contains`, `greater_than`, `less_than`, `is_empty`, and `is_not_empty`. Both branches must be connected. Nodes on an unselected branch receive a `skipped` record; a later failure stops remaining steps and reports `failed`, never success. Required inputs need a concrete value in the version before it can be approved.

The workflow's plain-language `conditions` list remains explanatory text. Runtime branching is represented by explicit `workflow.condition` nodes and labeled edges.

## Approval and duplicate protection

1. Validate the current editor contents. Invalid definitions cannot be approved.
2. Save changes. This creates a new revision and validation record.
3. Request approval for that saved revision.
4. The reviewer inspects the snapshot, action parameters, targets, expected results, and effects, then explicitly approves or denies it.
5. Run is a second explicit action. The server checks workspace ownership, approved request status, immutable version identity, and current revision before dispatch.

The database's unique `executions.approval_id` constraint prevents a second run for the same approval. Edits mark prior `pending` or `approved` requests `invalidated` and audit that transition. Historical version and execution records remain available.

## API additions and behavior

- `GET /v1/workflows/{workflow_id}/versions` now includes each version's stored `validation` result.
- `PATCH /v1/workflows/{workflow_id}` creates a new version and invalidates old approval requests after the revision check.
- `POST /v1/approvals/{approval_id}/decision` exposes the exact `workflow_version_id` in its response.
- `GET /v1/workflows/{workflow_id}/executions` returns the latest 50 workspace-scoped execution records with ordered steps.
- Existing `POST /v1/workflows/{workflow_id}/executions?approval_id=…` performs the approved action and returns status, version, approval, start/end, errors, and step results.

All domain routes remain workspace-scoped. The development single-user exception is still loopback-only and is rejected outside development. It does not bypass server validation or the approval requirement.

## Local migration and run instructions

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
alembic current
alembic upgrade head
alembic check
uvicorn gevax.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

The additive migrations `0004_phase6_version_validation`, `0005_execution_step_timestamps`, and `0006_workflow_version_changes` follow `0003_live_voice_foundation`. Together they add `workflow_versions.validation_json` and `changes_json`, `workflow_connections.when`, and `execution_steps.started_at` / `finished_at`. They do not drop or recreate tables. Downgrades remove those columns; back up any shared database before downgrading because validation results, version change summaries, branch labels, and timestamps would be lost.

Open `http://127.0.0.1:8000`, generate or create a task workflow, inspect its nodes, validate, and save. Request approval and confirm the review dialog. In local single-user mode, approve in the next explicit confirmation, then separately confirm **Run approved version**. Check the execution history and `/v1/tasks` to verify the real task row.

## Verification evidence

Automated verification: `54 passed, 3 skipped` (`python -m pytest -q`). The three skips are credential-gated integrations (Gemini Live and PostgreSQL test database checks). Ruff, JavaScript syntax, and Python compilation checks pass. Alembic reports `0006_workflow_version_changes (head)` and `No new upgrade operations detected.`

Terminal startup smoke test on `127.0.0.1:8011`: `/healthz`, `/readyz`, `/`, `/assets/workflow-editor.js`, and `/openapi.json` each returned HTTP 200; OpenAPI includes workflow version and execution-history routes. A follow-up page smoke check confirmed the visible editor entry point and workspace-task panel are served. The current configured database is SQLite, so this does not claim PostgreSQL was tested.

The browser helper could not reliably capture the page during this run, so visual rendering was not confirmed with a screenshot. The HTML/module delivery and JavaScript syntax are checked from the terminal; the user should refresh the local page to load the new editor.

## Current limits

- The only side-effect action is the first-party workspace task. Email, calendars, CRM, payments, shell commands, and arbitrary HTTP actions are unsupported and cannot be approved or run. There is no success stub for unavailable integrations.
- This executor runs synchronously in the API request and uses the configured database connection/pool timeouts. There is no external action timeout, background cancellation endpoint, or automatic retry. No currently registered action has a safe ambiguous-outcome retry contract; the unique approval execution guard prevents accidental repeat runs.
- Condition branching supports only declared input values and the operators listed above. It does not evaluate arbitrary expressions or scripts.
- The execution history route is workspace-scoped and limited to 50 records per workflow. A production retention/export policy is not configured.
- Existing pre-Phase-6 version rows may have an empty validation metadata object from the additive migration. The server still validates again before approval and execution.
- The local application database at verification time is SQLite. PostgreSQL-specific execution/migration integration must be run against an explicitly configured test PostgreSQL database before claiming that database as tested.
