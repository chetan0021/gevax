# GEVAX Phase 7: Integrations, Security, and Monitoring

## Status and scope

Phase 7 adds a backend integration boundary and one usable external integration: Slack Incoming Webhooks. Existing executable work remains available through `workspace.task.create`. No email, calendar, CRM, arbitrary HTTP, shell, or OAuth connector was added. Authentication is still the existing development arrangement; this phase does not make the app production secure.

The real Slack provider call has **not** been run from this development environment. Automated tests use a mocked HTTP result. Follow “Set up Slack locally” and send the explicitly confirmed test message to verify a real workspace.

## Current integrations and recommendation

| Integration | Current state | Purpose | Complexity / cost |
| --- | --- | --- | --- |
| Workspace task | Available | First-party persistent task action; no external account | Low; local database only |
| Slack Incoming Webhook | Implemented; needs local configuration and real verification | Approved workflow notifications to one selected channel | Low; Slack Free plan is available. A webhook post is irreversible from this API, so no retries are automatic. |
| Google Calendar / Gmail | Not implemented | Scheduling and email actions | Medium/high; OAuth client setup, scopes, consent, refresh/revocation, and Google API quotas. Revisit only when the product needs those actions. |
| CRM / task SaaS | Not implemented | Customer or project operations | Medium/high; vendor-specific OAuth/API scopes and often paid plans. No account or paid service was created. |
| Generic REST / arbitrary webhook | Not implemented | Flexible custom requests | High risk from SSRF and data exfiltration; do not enable until a constrained destination registry and stronger auth exist. |

Slack Incoming Webhooks are suitable for a hackathon demo because a successful approved workflow can create a visible message without a paid service or broad account access. Webhook URLs are bearer secrets. Slack documents the setup and warns that webhook messages cannot be deleted through the incoming-webhook API: [Slack Incoming Webhooks](https://api.slack.com/messaging/webhooks). The free tier is listed at [Slack pricing](https://slack.com/pricing/free). Verify current plan limits and workspace rules before use.

## Architecture and flow

```mermaid
flowchart LR
  UI[GEVAX browser UI] --> API[FastAPI integration routes]
  API --> CFG[Local backend environment]
  API --> DB[(Workspace ToolIntegration + AuditEvent)]
  EDIT[Visual workflow editor] --> WF[Versioned Workflow]
  WF --> APPROVAL[Approval bound to workflow version and integration fingerprint]
  APPROVAL --> EXEC[Server-side execution service]
  EXEC --> ADAPTER[Allowlisted Slack adapter]
  ADAPTER --> SLACK[Slack Incoming Webhook]
  EXEC --> HISTORY[(Execution + ExecutionStep)]
```

The user stores the webhook URL in the backend `.env`; it is never sent to the browser or stored in PostgreSQL. The database stores an environment-variable reference, the user-supplied channel label, and a one-way fingerprint used to detect a changed secret. The label is informational and is not verified by Slack; the webhook chosen in Slack determines the actual destination. The approval snapshot contains the workspace integration ID, channel label, and fingerprint—not the webhook URL. If the workflow or integration changes, the approval must be requested again.

The Slack adapter accepts only HTTPS Slack webhook hosts and `/services/` paths, disables redirects, applies an eight-second default timeout, validates Slack's `200` plus `ok` response, and never retries POSTs. A timeout can leave message delivery ambiguous; check Slack before manually re-running. Each approved approval can execute only once. Failed steps are recorded with a safe error code and HTTP status; request logs omit message bodies, webhook URLs, and response bodies.

## Data changes

Migration `0007_approval_integration_snapshot` adds nullable-safe JSON storage (default `{}`) to `approval_requests`. It is additive and does not drop or rewrite existing rows. `ToolIntegration` already existed and is reused; there is no duplicate integration table. Downgrade drops only the new snapshot column and therefore loses approval integration snapshots. Do not downgrade after approvals using Slack unless that loss is acceptable. Existing migrations and data are retained.

## Set up Slack locally (beginner steps)

1. Open the [Slack API app page](https://api.slack.com/apps). Sign in to the Slack workspace you want GEVAX to message. Use a workspace you control; a Slack Free workspace is sufficient for this webhook demonstration.
2. Choose **Create New App** → **From scratch**, name it `GEVAX Demo`, and select your workspace.
3. In the app settings, open **Incoming Webhooks**, turn **Activate Incoming Webhooks** on, then choose **Add New Webhook to Workspace**.
4. Select the destination channel, review the permission request, and choose **Allow**. Slack creates a webhook URL. Treat it like a password. Do not paste it into ChatGPT, a workflow, a screenshot, or a GitHub issue.
5. Open the local GEVAX `.env` file in Notepad and add one line (replace the right-hand side locally with the URL Slack showed you):

   ```dotenv
   GEVAX_SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
   GEVAX_SLACK_TIMEOUT_SECONDS=8
   ```

   Do not put quotation marks around the value. `.env` is excluded from Git; `.env.example` contains only a blank setting. Never commit `.env`.
6. Restart the GEVAX backend so it reads the new environment. From PowerShell in the project folder:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python -m uvicorn gevax.main:app --host 127.0.0.1 --port 8000
   ```

   If port 8000 is already occupied, stop the existing GEVAX server first or use its current local port. Binding to `127.0.0.1` keeps this development server on your computer.
7. In a second PowerShell window, verify only whether the key loaded; this command does not print it:

   ```powershell
   .\.venv\Scripts\python.exe -c "from gevax.config import Settings; print('Slack credential loaded' if Settings.from_env().slack_webhook_url else 'Slack credential missing')"
   ```

   Expected output: `Slack credential loaded`.
8. Open the local GEVAX page, scroll to **Integrations & monitoring**, enter the channel label (for example `#gevax-demo`), and select **Connect configured Slack**. This saves safe metadata only.
9. Select **Send test message** and confirm the browser prompt. This makes one real Slack post and incurs no paid-service creation by GEVAX. Success shows HTTP status and latency and records an audit event. Verify the message in the selected Slack channel.

The setup asks for no Slack OAuth scopes. The webhook is constrained to post to the channel selected during Slack authorization; a workflow cannot change the destination. Slack does not provide a token refresh flow for this webhook. GEVAX's **Disconnect** disables the local integration only; to revoke it, open the Slack app at [api.slack.com/apps](https://api.slack.com/apps), select `GEVAX Demo` → **Incoming Webhooks**, and remove/revoke that webhook. Then remove `GEVAX_SLACK_WEBHOOK_URL` from `.env` and restart the backend.

## Using Slack in an executable workflow

1. Create or open a workflow in the visual editor and choose **Add Slack message**.
2. Enter the exact message text. The workflow version records that text, so it is visible to the reviewer.
3. Save and validate the workflow. The integration must show **connected**. If it is missing or its credential changed, approval is blocked.
4. Request approval and review the version. The action calls Slack's configured channel; the editor identifies the external Slack action and the integration requirement.
5. Approve, then choose **Run approved version**. Execution history records provider, HTTP status, and duration. A failed Slack response is a failed step, not a successful execution.

Slack webhooks do not support a general idempotency key and cannot delete a posted message through this API. GEVAX prevents duplicate requests for a single approval, but a network timeout after Slack accepted the post is still ambiguous. Do not auto-retry that case.

## API reference

All routes require the existing `current_principal`; connect, test, disconnect, and monitoring require workspace admin/owner. The local single-user mode is loopback-only. There is no public access recommendation while login/authentication is postponed.

| Method and path | Purpose | Request / response notes |
| --- | --- | --- |
| `GET /v1/integrations` | List sanitized provider state | Returns `not_configured`, `connected`, `credential_changed`, or `disconnected`; never returns a URL |
| `POST /v1/integrations/slack/connect` | Attach local webhook config to current workspace | `{"schema_version":"v1","channel_label":"#gevax-demo"}`; returns sanitized state |
| `POST /v1/integrations/slack/test` | Send one explicit test message | No body; returns `provider`, `http_status`, `duration_ms`; may create a real Slack message |
| `DELETE /v1/integrations/slack` | Disable local integration | No body; does not revoke the credential in Slack |
| `GET /v1/monitoring/summary` | Read current-day execution totals and safe integration state | Admin/owner only |
| `GET /v1/tools` | List executable action schemas | Includes `slack.message.send` |
| `POST /v1/workflows/{workflow_id}/executions?approval_id=…` | Execute approved workflow version | Server checks workspace, workflow version, approval, and integration snapshot |

Errors include `401` missing/invalid bearer auth, `403` insufficient role or loopback restriction, `409` changed/disconnected integration or stale approval, `422` invalid workflow / missing integration, `502` Slack failure, and `503` missing or invalid local webhook configuration. The app's OpenAPI page at `/docs` is the machine-readable reference.

## Security and operational review

- Credentials: backend environment only; no secret response, database plaintext, client bundle, audit detail, or application log.
- Destination / SSRF: fixed allowlist of Slack webhook hostnames and `/services/` path; arbitrary URLs and redirects are rejected.
- SQL injection: SQLAlchemy statement parameters are used for new routes; no user-created SQL.
- Workspace isolation: integration lookup/update is constrained by principal workspace. Workflow/execution and audit tables preserve workspace IDs.
- Approval: exact workflow version plus destination label/fingerprint are bound; connect/disconnect invalidates affected pending/approved requests; live fingerprint mismatch is rejected at execution.
- CORS / CSRF: CORS remains the configured local origin allowlist. API uses bearer auth outside the development single-user mode and no cookie session. Do not expose the development server to a public network.
- Logging: API logs method/path/status/request ID. Slack logs provider/status/duration only; no URL, payload, message, token, or provider response body.
- Rate limits: Slack-side 429 is recorded as failure and is not automatically retried. A general distributed application rate limiter is not installed; current dev-only server is loopback-limited. Production needs shared rate limiting and authentication.
- File uploads: no upload route was added in this phase. Existing document ingestion does not expose arbitrary server filesystem paths.
- Monitoring: execution records and step outcomes remain the source of truth; `/v1/monitoring/summary` shows daily totals. This is not a metrics backend, alerting system, or production observability stack.
- OAuth / token refresh: not applicable to incoming webhooks. Revoke at Slack if exposed.
- Secret rotation: update the local `.env`, restart, reconnect integration, then request new approvals. Old approvals fail the fingerprint check.

## Migration, setup, and tests

Inspect pending migrations:

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic heads
```

Apply migration 0007 (additive only) to the configured database:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Then verify:

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m pytest -q
```

Current automated evidence: unit/API tests stub Slack HTTP so tests never post messages to an actual workspace. Tests cover host restrictions, timeout and provider errors, rate limiting, admin gating, secret non-disclosure, unconfigured-workflow blocking, successful mocked execution results, migration metadata, and existing regression suite. A live test requires the local webhook setup above and an explicit confirmation in the GEVAX page. No real Slack call or paid service was created during automated testing.

## Remaining limits and next steps

1. Configure a Slack webhook locally and run the one explicit test message.
2. Apply Alembic 0007 to the intended PostgreSQL database after checking `alembic current`; do not reset the database.
3. Verify one approved Slack workflow in the connected channel and inspect its execution history.
4. Before any public deployment, implement Phase 9 authentication, shared rate limits, secret storage/rotation suitable for deployment, and production monitoring.

Phase 7 is not claimed complete until the real Slack delivery and migration against the intended database are verified. Stop here for your approval before Phase 8.
