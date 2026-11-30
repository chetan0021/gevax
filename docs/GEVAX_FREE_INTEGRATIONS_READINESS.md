# GEVAX Free Integrations Readiness

**Project:** Gemini Enterprise Voice Automation eXecution  
**Review date:** 2026-11-30  
**Runtime posture:** local development only; authentication remains development-mode and the app must not be exposed publicly.

## Executive summary

GEVAX now has executable, registry-validated workflow capabilities for workspace tasks, Slack, Telegram, GitHub Issues, Google Sheets, Discord webhooks, and Notion page creation. The integration marketplace reads the same backend registry, reports connection/test status, provides search and category filters, and shows recent connection activity and provider-specific workflow execution history.

No external integration is currently confirmed connected. The Slack webhook is now configured in the ignored local `.env`, but the app could not save its connection state because the configured PostgreSQL database is missing `tool_integrations.provider_key`. A single real Slack adapter test returned a network error with an uncertain delivery outcome, so the message may or may not have arrived; it was not retried. Telegram, GitHub, Sheets service-account, Discord, and Notion credentials remain absent. An outbound Gemini HTTPS model-access check failed with `ConnectError`; no provider response was received. Do not interpret mocked provider tests as real connection tests.

The Google Sheets API is available without a Google Cloud billing account. The implementation uses a dedicated Google service account that is shared only to one spreadsheet. No new Google API key was generated, the Gemini model/audio architecture was left as configured, and Supabase was not accessed or changed.

## Provider capability matrix

| Provider | Current state | Executable workflow capability | Authentication / account setup | OAuth required? | Webhook? | Cost and quota notes | Real connection result |
|---|---|---|---|---|---|---|---|
| GEVAX Workspace | Implemented | `workspace.task.create` | Current local workspace context | No | No | Local database operation | Exercised end to end against isolated SQLite; task persisted |
| Slack | Implemented from the previous phase | `slack.message.send` | Incoming webhook URL, server-side in `.env` | No | Yes | Slack Free is $0 and includes up to 10 apps. Webhook posting is an external message and cannot be deleted through the webhook. Workspace plan/admin settings may constrain access. | Webhook configured; GEVAX DB connect blocked by missing `provider_key`; one direct adapter test had network error / uncertain delivery |
| Telegram | Implemented in this phase | `telegram.message.send` | Bot token from BotFather; chat ID is an explicit approved workflow input | No | No | Standard Bot API use is free. GEVAX does not enable paid broadcasts or Telegram Stars. Respect provider 429 limits. | Not tested: bot token is absent |
| GitHub Issues | Implemented in this phase | `github.issue.create` | Fine-grained PAT restricted to one repository; Issues write permission; repository set locally | No | No | GitHub Free is $0/month. API rate limits apply; repository access and organization policy still apply. | Not tested: token and repository are absent |
| Google Sheets | Implemented in this phase | `google.sheets.rows.append` | Dedicated service account, one spreadsheet ID; share that spreadsheet with the service-account email | No user-consent OAuth flow. Server-to-server service-account token exchange is used. | No | Sheets API use is documented as no additional cost. Current standard quotas shown by Google: 300 reads and 300 writes/minute/project; 60 reads and 60 writes/minute/user/project. Over-quota requests return 429 and do not create a usage charge. | Not tested: service-account JSON and spreadsheet ID are absent |
| Discord | Implemented in this phase | `discord.message.send` | Incoming webhook URL, stored only in local `.env` | No | Yes | Requires a Discord server/channel. Discord enforces API/webhook rate limits; the reviewed API docs don't state a per-call price. GEVAX does not enable a paid feature. | Not tested: webhook is absent |
| Notion | Implemented in this phase | `notion.page.create` | Internal integration token and a parent page shared with the integration | No for an internal integration; public integrations would use OAuth and are out of scope | No | Notion Free is $0 for individual use. Team Free workspaces have content/block limits; API requests are rate-limited. Current docs show 180 requests/minute per connection for non-Business/Enterprise plans plus workspace limits. | Not tested: token and parent page ID are absent |
| Google Calendar | Catalog only | None | Existing OAuth helper code is not connected to start/callback routes or an executable adapter | Planned OAuth | No | No API calls are made | Not connected; correctly marked planned |
| Gmail / Drive | Catalog only | None | No working connector or authorization route | Planned OAuth if revisited | No | No API calls are made | Not connected |
| Microsoft 365, Jira | Catalog only | None | No executable connector | Likely OAuth/API token depending on service | No | No API calls are made | Not connected |

### Actual configuration inspection

Configuration was loaded through the existing project `.env` loader. Only presence flags were displayed; secret values were not printed.

- Gemini key configured: **yes**; model remains `gemini-3.8-live`.
- Slack webhook configured: **yes**. Telegram, GitHub, Google Sheets, Discord, and Notion settings configured: **no**.
- Google OAuth client configured: **no** (not required for the service-account Sheets connector).
- `.env` is ignored by Git.
- Supabase and the database schema were not inspected or modified in this integration task.

## Implemented workflow and execution controls

- Trusted Python provider manifests register all executable actions; workflow input and provider output are validated against strict Pydantic schemas. Unknown fields are rejected.
- Approval remains required by the workflow engine and binds to the immutable workflow version and integration configuration snapshot. A changed provider connection invalidates outstanding approvals.
- Integration credentials are only resolved from an explicit environment-variable allowlist. API responses, card data, audit entries, and logs contain no credential values. The marketplace never accepts a credential in a browser request body.
- `GEVAX_DATABASE_URL` remains the existing Supabase/PostgreSQL configuration; local test clients continue to use isolated SQLite.
- The execution claim is committed before any workflow action is dispatched. A step status of `running` is committed before the connector call. If a process or response is interrupted, the record remains available for manual reconciliation.
- All external write capabilities are marked non-idempotent and use a single attempt. On timeout/network loss after dispatch, the step is recorded as `outcome_uncertain` when possible. GEVAX does not automatically replay Telegram/Slack/Discord messages, GitHub issues, Notion pages, or Sheets append requests.
- The marketplace shows recent provider executions and flags `running` or `outcome_uncertain` steps with “check provider before retrying.” Inspect the target service and execution record before taking any recovery action.
- Slack's test action intentionally posts a visible test message. Other implemented provider test actions are read-only (Telegram bot identity, GitHub repository, Google spreadsheet metadata, Discord webhook identity, and Notion integration identity).

## Local setup

The app reads `C:\Users\Chetan\Documents\GEVAX\.env` when `src/gevax/config.py` is imported. Keep provider values there, not in the frontend, workflow definitions, screenshots, chat, or Git. The existing `.env` is Git-ignored. Restart the backend after changing it.

Example start/check commands in PowerShell:

```powershell
Set-Location C:\Users\Chetan\Documents\GEVAX
.\.venv\Scripts\Activate.ps1
python -m uvicorn gevax.main:app --reload --host 127.0.0.1 --port 8000
```

In another terminal:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/healthz
Invoke-RestMethod http://127.0.0.1:8000/readyz
```

The app should stay on `127.0.0.1`; do not expose it publicly while user authentication is deferred. In the page's **Integrations & monitoring** section, choose a category or search, set the listed variable(s) in `.env`, restart the app, click **Connect from local .env**, then run **Test connection**. A connection is shown as `connected` only after that test succeeds.

Disconnect disables the local GEVAX connection; it does not revoke or remove an external credential. Remove/revoke the relevant credential in its provider dashboard and local `.env` separately when retiring it.

### Slack incoming webhook

1. Use a [Slack Free workspace](https://slack.com/pricing/free) if you don't already have one; the current Free plan includes up to 10 apps. In [Slack API app settings](https://api.slack.com/apps), create or select an app in the target workspace.
2. Enable **Incoming Webhooks**, add a webhook to a test channel, and keep the generated URL private.
3. Set `GEVAX_SLACK_WEBHOOK_URL` in the local `.env`; restart GEVAX.
4. Configure Slack in the marketplace, then confirm the prompt before **Send test message**. This sends a real message to the selected channel.
5. Revoke/delete the webhook in Slack if it is no longer needed.

### Telegram Bot API

1. Open Telegram and create a bot with [@BotFather](https://t.me/BotFather).
2. Store its token as `GEVAX_TELEGRAM_BOT_TOKEN` in local `.env`; restart GEVAX.
3. Start a private chat with the bot. A workflow must include the real chat ID as an explicit input; GEVAX does not invent a recipient.
4. Connect and test. The test calls `getMe` and does not message anyone. Sending a message requires an approved workflow.
5. Revoke/reset a bot token with BotFather if it leaks. Standard send rates are used; the paid broadcast option is never requested.

Official setup and limits: [Telegram Bot API](https://core.telegram.org/bots/api), [Bots FAQ](https://core.telegram.org/bots/faq), and [Telegram API terms](https://core.telegram.org/api/terms).

### GitHub Issues

1. Create a [fine-grained personal access token](https://github.com/settings/personal-access-tokens/new), select only the required repository, and grant **Issues: read and write**. Use the shortest practical expiration.
2. Set `GEVAX_GITHUB_TOKEN` and `GEVAX_GITHUB_REPOSITORY=owner/repository` in local `.env`; restart GEVAX.
3. Connect and test. The test reads repository metadata. Issue creation is a separate approved action and can notify repository watchers.
4. Revoke the token in [GitHub token settings](https://github.com/settings/personal-access-tokens) when no longer needed.

Official docs: [GitHub Free plan](https://github.com/pricing), [REST authentication](https://docs.github.com/en/rest/authentication/authenticating-to-the-rest-api), [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), and [create an issue](https://docs.github.com/en/rest/issues/issues).

### Google Sheets without linking Cloud billing

This connector uses a service account and a single shared spreadsheet; it does not require a browser OAuth client or a billing account.

1. In [Google Cloud Console](https://console.cloud.google.com/), select the existing project and enable **Google Sheets API**. Do not link billing or upgrade the project.
2. Under **IAM & Admin → Service Accounts**, create a dedicated service account for GEVAX. Do not grant broad project roles.
3. Create a JSON key for that service account and store it locally. Copy its compact JSON content into the single-quoted `GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON` value in local `.env`; never paste it into chat or commit it.
4. Share only the target Google spreadsheet with the service account's `client_email` as an editor. This file sharing is what grants access; Cloud IAM roles alone do not share Sheets files.
5. Set `GEVAX_GOOGLE_SHEETS_SPREADSHEET_ID` to the ID in that sheet's URL and restart GEVAX.
6. Connect and test. The test reads spreadsheet metadata. Row appends require approval, use `RAW` input mode to keep text such as `=...` literal, and are not automatically retried.
7. Disable/delete the service account key in Cloud Console and remove its local value when no longer needed.

Google confirms the Sheets API has no additional usage cost and provides quota limits in [Sheets API usage limits](https://developers.google.com/workspace/sheets/api/limits). Service-account setup and file sharing are described in [Google Workspace credentials](https://developers.google.com/workspace/guides/create-credentials), [server-to-server OAuth](https://developers.google.com/identity/protocols/oauth2/service-account), and [Sheets scopes](https://developers.google.com/workspace/sheets/api/scopes). The implementation requests the Sheets scope and the service account should have access only to the spreadsheet explicitly shared with it.

### Discord webhook

1. In the desired Discord server/channel, open **Edit Channel → Integrations → Webhooks**, create a webhook, and copy the URL.
2. Set `GEVAX_DISCORD_WEBHOOK_URL` in local `.env`; restart GEVAX. Treat the full URL as a password.
3. Connect and test. The test reads webhook metadata; message sending requires approval.
4. Delete/rotate the webhook in Discord to revoke it.

Official docs: [Discord webhook API](https://discord.com/developers/docs/resources/webhook) and [Discord webhook guidance](https://discord.com/safety/using-webhooks-and-embeds).

### Notion

1. Create an **internal connection** in the [Notion developer portal](https://www.notion.so/profile/integrations) for the workspace.
2. Grant only the capabilities needed to create pages. Copy the integration token into local `.env` as `GEVAX_NOTION_TOKEN`.
3. Share the intended parent page with the integration from that page's **… → Add connections** menu.
4. Set `GEVAX_NOTION_PARENT_PAGE_ID` to that page's ID; restart GEVAX.
5. Connect and test. The test reads the integration identity. Page creation is an approved action.
6. Revoke/delete the connection from Notion if it is no longer needed.

Official docs: [Notion Free plan](https://www.notion.com/en-us/pricing), [authorization](https://developers.notion.com/guides/authorization/overview), [API introduction](https://developers.notion.com/reference/intro), and [request limits](https://developers.notion.com/reference/request-limits).

## Google and Gemini decisions

- The Google Cloud project currently has no billing account linked. This work did not link one or create paid infrastructure.
- Google Sheets is the only Google Workspace API implemented in this milestone. Its official API usage documentation says calls are available at no additional cost and quota excess does not bill the Cloud project.
- No Google Calendar, Gmail, Drive, or Docs OAuth flow is required or implemented here. Calendar helper code from the previous foundation remains non-executable; the catalog labels Calendar as planned.
- The configured Gemini model stays `gemini-3.8-live`; no replacement key was created and no model/audio architecture change was made. Current official Gemini pricing lists free-tier Live input/output for this model, but the account's actual rate/quota state is not exposed to this environment. Search grounding remains disabled. Google's pricing lists 5,000 free Search requests/month shared across Gemini 3+ models, then $14 per 1,000 Search requests; one user prompt may trigger multiple Search queries. No grounding call was made.
- A metadata GET to the existing model endpoint failed before receiving an HTTP response with `ConnectError`. A previous Live WebSocket attempt also failed at the configured proxy before reaching Google. No Gemini output or provider usage was produced by these checks. Terminal HTTPS/WSS is therefore blocked or unavailable; the existing key cannot be declared valid from this run.

Official Gemini references: [Live API](https://ai.google.dev/gemini-api/docs/live), [Gemini Live model](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live), and [pricing](https://ai.google.dev/gemini-api/docs/pricing).

## Test evidence

| Test class | Evidence | Result |
|---|---|---|
| Full automated suite | `.venv\Scripts\python.exe -m pytest -q -rs` | **142 passed, 3 skipped**. Skips: opt-in live Gemini test and two PostgreSQL integration checks requiring `GEVAX_TEST_POSTGRES_URL`. |
| Provider unit tests | Mocked `httpx` responses/errors for Telegram, GitHub, Google Sheets, Discord, Notion, and Slack | Success schemas, provider HTTP errors, rate limiting, timeout uncertainty, strict A1 ranges, RAW Sheets writes, and no automatic duplicate sends checked. |
| Workflow approval/execution | API tests with isolated SQLite and mocked GitHub provider | Capability unavailable before connection/test, approved GitHub issue action recorded, provider output validated, same approval rejected on duplicate request. |
| Durable dispatch claim | Separate observer DB session in mocked dispatch test | Committed execution and `running` step were visible before capability dispatch. |
| Marketplace API | Local FastAPI test client | Catalog, capability list, local-env connect, test status, disconnect, workspace scoping, activity and execution-history routes exercised. |
| Live provider tests | Gemini REST model metadata request and one Slack webhook test attempt | Gemini request blocked by terminal `ConnectError`. Slack adapter returned `network_error` with `outcome_uncertain`; delivery cannot be confirmed, so no retry was made. **No provider is reported connected.** |
| Frontend validation | `node --check src/gevax/static/app.js` | Passed syntax check. No browser automation bridge was available for visual/interactivity QA. |
| Style and patch checks | Ruff on changed backend/tests; `git diff --check` | Passed after cleanup; Git may print normal line-ending notices. |

## Limitations and next steps

1. Add each integration's credential only to the ignored local `.env`, restart, connect in the marketplace, then perform its read-only connection test. No credential needs to be sent in chat.
2. Before running any write test, make a dedicated sandbox channel/repository/spreadsheet/parent page. Slack test sends an actual message; workflow actions are explicitly approved but create real external data.
3. Verify one harmless real workflow per provider after credentials and outbound network access are available. Record the resulting external object ID and GEVAX execution record; never claim a provider is connected solely because it is configured.
4. Google Sheets setup requires a service account key that the user must create and store locally. If policy disallows service-account keys, do not use this connector; a separate OAuth web flow requires a security design and is not implemented here.
5. A provider POST can succeed even if its response is lost. GEVAX preserves a running/uncertain execution and avoids retries, but it does not automatically search each external service for a duplicate or offer a provider-specific repair action. Reconcile in the destination service before any manual repeat.
6. Authentication remains deferred. Keep the app bound to loopback and continue using development-only workspace access.
7. No commit or push was made. The working tree includes changes from earlier GEVAX phases; preserve and review all of them before any eventual commit.

## Slack test follow-up (2026-12-01)

- The webhook was added only to the ignored local `.env`; it was not added to source files or Git.
- The development seed command created only missing demo workspace/user rows using its repeatable existing mechanism.
- GEVAX `POST /v1/integrations/slack/connect` returned HTTP 500 before saving a connection. The server error identifies missing `tool_integrations.provider_key` in the configured PostgreSQL schema. The existing `0009_secure_connections` migration contains this column, but it was not applied because remote schema changes require separate approval.
- A separate read-only PostgreSQL inspection found remote revision `0007_approval_snapshot`; local Alembic head is `0009_secure_connections`. `tool_integrations.provider_key` is absent remotely. `alembic current` itself stopped before connecting because the repository migration safety guard requires explicit authorization. No migration or schema operation was run.
- Reaching local head requires pending `0008_knowledge_chunks` (knowledge file metadata/chunks) and `0009_secure_connections` (integration connection metadata plus credential/OAuth tables). Both upgrades are additive; downgrades can remove added data and were not run.
- The GEVAX Slack adapter then made one test POST. It returned `network_error` with `outcome_uncertain=true`; no response from Slack confirmed whether the message arrived. Do not retry until checking `#gevax-test` for the test message.
- The webhook URL was pasted into chat and should be treated as exposed. Revoke/regenerate it in Slack after checking the channel, then replace the local `.env` value directly without sharing the new URL.
