# GEVAX Phase 7B: Secure Integration and Connection Manager

**Review date:** 2026-11-30  
**Status:** Local secure foundation implemented; migration prepared but not applied; Google authorization and provider calls not live-tested.

## Summary

This phase extends the existing FastAPI, SQLAlchemy, Alembic, provider-registry and workflow execution stack. It does not replace the registry or create new executable workflow capabilities.

The two currently executable capabilities remain `workspace.task.create` and `slack.message.send` through the legacy Slack Incoming Webhook. Google Calendar OAuth and credential-management services now have a tested backend foundation, but there is no Google connect/callback API route, frontend connect button, Google Calendar event API connector, or live Google authorization. The Google provider remains unavailable in the executable capability registry. Gmail, Drive, Docs and Slack OAuth remain future work.

No secrets were created or written to `.env`, no external account was authorized, no provider API call was made, and no database was connected or changed. Migration `0008_knowledge_chunks` was not applied. Migration `0009_secure_connections` is a local proposal depending on 0008 and must be reviewed before any upgrade.

## Existing integration architecture reviewed

The current framework in `src/gevax/integration_framework.py` is reused:

- Trusted Python connectors register versioned provider and capability manifests.
- Each capability declares strict input/output schemas, permissions, risk, retry/idempotency policy, and approval requirements.
- `ProviderRegistry` rejects planned entries that declare executable capabilities.
- Dispatcher validates input and output against registered Pydantic models before returning a result.
- Existing `ToolIntegration` rows are workspace-scoped and have one `(workspace_id, tool_key)` connection record per tool key.
- `services.integration_snapshot()` binds workflow approval to connection configuration, enablement, scopes, and the connection revision.
- Existing API routes enforce current workspace scoping and admin checks for connection management. Activity is recorded in `audit_events`.
- Workflow validation and execution continue to require registered capabilities and the existing approval flow.

### Current limits

- Slack remains a single server-configured Incoming Webhook. It is not Slack OAuth, supports only outbound messages, and cannot read/search/manage messages or channels.
- `SettingsCredentialResolver` only resolves the configured Slack webhook reference.
- No generic credential-management HTTP API, Google OAuth HTTP callback route, background token refresh worker, Google Calendar API executor, or scheduled OAuth transaction cleanup worker is wired into the application.
- The existing application identity model is not a production multi-user boundary. Keep the service local and do not expose it publicly before the final authentication/security phase.

## Implemented secure foundation

### Encrypted credential vault

`src/gevax/credential_vault.py` uses AES-256-GCM from the direct `cryptography` dependency. Each ciphertext has a unique 96-bit nonce and authenticated additional data bound to the workspace ID, integration ID, and credential kind. An attacker cannot move ciphertext between workspaces/connections or relabel an access token as a refresh token without authentication failure.

The vault supports encrypted access-token, refresh-token and provider-secret records. It stores ciphertext, nonce and a key ID in the database, never plaintext. Database access is workspace-filtered, and the database also has a composite workspace/connection foreign key. Safe metadata output excludes nonce and ciphertext. Credential writes, re-encryption, deletion, OAuth start and OAuth-state consumption add secret-free `audit_events`.

### Key management

The vault reads a keyring mapping from:

- `GEVAX_CREDENTIAL_ENCRYPTION_KEYRING_JSON`: JSON object whose values are Base64-encoded 32-byte keys.
- `GEVAX_CREDENTIAL_ENCRYPTION_ACTIVE_KEY_ID`: key ID used for new encryption.

Missing/invalid keys fail closed when the vault is constructed. Application startup does not generate or print keys. Use the local ignored `.env` only for local development; production requires a managed secret or key-management service outside PostgreSQL. Never put keys in source control, SQL, workflow configuration, browser storage, logs, or chat.

Key loss means stored tokens cannot be decrypted. They cannot be recovered from the ciphertext without the key; users must reconnect provider accounts. During rotation, configure both the old and new keys, set the new key ID active, run the per-connection re-encryption operation, verify no rows use the old ID, then remove the old key. Do not remove the only key that can decrypt existing rows. A protected offline copy of the keyring is therefore needed if preserving connected accounts matters. Database backups alone are insufficient.

Sensitive `Settings` fields, including the database URL, API keys, webhook URL, OAuth client secret and encryption keyring, are excluded from the settings object's `repr` to reduce accidental log leaks.

To create a new development key without printing it, run this in PowerShell from the project directory. It appends to the ignored `.env`; it does not connect any provider:

```powershell
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 32
$rng.GetBytes($bytes)
$key = [Convert]::ToBase64String($bytes)
$keyring = '{"local-v1":"' + $key + '"}'
Add-Content -LiteralPath .env -Value "`nGEVAX_CREDENTIAL_ENCRYPTION_ACTIVE_KEY_ID=local-v1`nGEVAX_CREDENTIAL_ENCRYPTION_KEYRING_JSON=$keyring"
[Array]::Clear($bytes, 0, $bytes.Length)
$rng.Dispose()
Remove-Variable key, keyring, bytes, rng
```

Do not run this on a shared or public machine. Verify `.env` is ignored with `git check-ignore .env`; never print the variable to verify it. This key only enables encrypted local storage; it does not connect Google or make an OAuth route available.

### OAuth state and PKCE primitives

`OAuthStateService` creates a cryptographically random state, stores only its SHA-256 hash, encrypts the PKCE verifier, binds the record to provider/workspace/initiating user/exact callback/scopes, gives it a short expiry, and atomically marks it consumed once. It rejects unregistered providers, scopes, redirects and cross-workspace initiators. State values and verifiers are excluded from representations and audit details. Expired transactions can be removed with its purge method; an application background task has not yet been wired.

`src/gevax/google_oauth.py` adds a Google Calendar OAuth client with fixed Google HTTPS endpoints, a strict read-only Calendar scope allowlist, authorization-code exchange, token response validation, refresh-token handling and remote revocation. Network redirects are disabled, requests have a timeout, error messages do not include provider response bodies, scope expansion is rejected, and `invalid_grant` marks the connection as requiring reauthorization. These functions make provider requests only when explicitly called. They are tested with mocked HTTP responses only.

OAuth client ID/secret and redirect URI settings are read from `GEVAX_GOOGLE_OAUTH_CLIENT_ID`, `GEVAX_GOOGLE_OAUTH_CLIENT_SECRET` and `GEVAX_GOOGLE_OAUTH_REDIRECT_URI`. They are not set in this workspace. `GoogleOAuthConfig.from_settings()` fails when required values are absent. No callback route currently consumes those settings. The service sends an S256 PKCE challenge; Google's documentation clearly confirms PKCE for installed-app clients, while its web-server guide does not clearly establish support for this web-client type. Confirm the client-type compatibility before any live Google consent attempt.

### Connection state and approval binding

`ToolIntegration` is extended with provider identity, external account label/ID, granted scope list, lifecycle state, revision and last-health timestamp. Approval snapshots include connection revision/status and granted scopes; changing the connection invalidates an approval's material snapshot. Slack connect/test/disconnect update the new state fields while preserving the existing webhook implementation.

The existing unique constraint still permits only one connection for each `(workspace_id, tool_key)`. Supporting multiple accounts for the same provider in one workspace will need a separately reviewed uniqueness redesign and corresponding workflow connection selection.

## Database proposal and migration safety

Migration [0009_secure_integration_connections.py](../alembic/versions/0009_secure_integration_connections.py) follows `0008_knowledge_chunks` and adds:

1. Connection metadata columns and a unique `(id, workspace_id)` key on `tool_integrations`.
2. `integration_credentials`, with one encrypted value per connection and credential kind, a composite workspace foreign key, and credential-kind constraint.
3. `oauth_transactions`, with hashed state, encrypted PKCE verifier, workspace/user association, exact redirect URI, requested scopes, expiry and one-time consumption timestamp.

The migration includes existence checks because the current `0001_initial` migration creates tables from live ORM metadata; this historical baseline can already contain newer fields/tables in a fresh test database. On a real database stopped at 0008, the migration adds the missing columns and tables. This dynamic initial-migration behavior remains technical debt; use a PostgreSQL schema diff against the actual remote schema before any apply.

The downgrade drops encrypted provider credentials and outstanding OAuth transactions, then removes connection metadata. That permanently deletes connected provider secrets and state. Do not downgrade after connections have been stored without first accepting that loss and disconnecting/revoking provider access.

Migration 0009 was exercised only through the isolated SQLite Alembic test path. No PostgreSQL compatibility test was run because a dedicated test PostgreSQL URL was not available. No remote migration or schema query was performed. Never apply `upgrade head` as part of this task; review the 0008/0009 chain and actual Supabase state first.

## Google Calendar manual setup (future, not needed yet)

Do not create credentials until the Google connect/callback routes are implemented and the application supplies the exact redirect URI. The URI used by unit tests is a design placeholder, not a live callback.

When the Google Calendar pilot is approved:

1. Open [Google Cloud Console](https://console.cloud.google.com/) and select or create a development project.
2. Open **APIs & Services → Library**, search for **Google Calendar API**, and enable only that API. If Google prompts for billing, stop and report it; do not enable billing.
3. Open **Google Auth Platform** for the project. Configure app name and support email. For a personal local test, select the available personal/testing audience; if configured as External in Testing, add the Google account used for the test as a test user.
4. Create an OAuth client with application type **Web application**. Add only the exact redirect URI supplied by a future GEVAX callback route. Google's authorization server requires the callback to exactly match the registered URI; it permits local loopback HTTP for local development. The web client secret stays in backend `.env`; this local test is not a production OAuth deployment.
5. Start with the single scope `https://www.googleapis.com/auth/calendar.events.readonly`. Add `calendar.calendarlist.readonly` only if the implementation must enumerate the user's calendar list. Do not grant Calendar write, Gmail, Drive or Docs access during the read-only pilot.
6. Store the OAuth client ID, client secret and callback locally using the three `GEVAX_GOOGLE_OAUTH_*` settings in `.env`. Never paste them into chat or commit them. Verify only that each setting is loaded, without printing its value.
7. Complete a real connection only after the callback is available and the user explicitly confirms the OAuth prompt. Test one read against the intended test account, verify scopes and then disconnect/revoke if the pilot is abandoned.

Current official Google guidance was checked on **2026-11-30**: [web-server OAuth flow](https://developers.google.com/identity/protocols/oauth2/web-server), [Calendar API scopes](https://developers.google.com/workspace/calendar/api/auth), [Google Auth Platform setup](https://support.google.com/cloud/answer/15544987), [OAuth best practices](https://developers.google.com/identity/protocols/oauth2/resources/best-practices), and [PKCE for installed apps](https://developers.google.com/identity/protocols/oauth2/native-app). Google's docs require exact redirect matching, recommend offline access for server-side work that must refresh tokens, and advise encrypting tokens at rest. Calendar scopes should be kept narrowly focused. The web-server OAuth page does not document `code_challenge` parameters, so current PKCE use with the planned web-client flow must be verified before live authorization. No consent was attempted.

Google's revocation documentation warns that revocation may remove scopes previously granted to the project and invalidates its issued tokens; the effect may take time. Check whether the Cloud project is shared with another app before revoking ([token revocation](https://developers.google.com/identity/protocols/oauth2/web-server#tokenrevoke)).

The OAuth consent screen in Testing mode may impose a refresh-token lifetime restriction; verify the current project status and Google OAuth testing policy at setup time. Do not treat local mocked refresh tests as evidence of Google account authorization.

## Slack

The Slack Incoming Webhook remains available as a legacy local connector and is not automatically migrated to OAuth. A future Slack OAuth connector should use provider-specific trusted endpoints, per-workspace encrypted tokens, minimal `chat:write` scope for an initial test send, and explicit approval for workflow messages. Add history/search/channel/user scopes only for a specific workflow need. Webhook URLs are secrets and cannot provide Slack API read/search/channel discovery capabilities.

## Testing evidence

The following focused command was run after implementing this foundation:

```text
.\.venv\Scripts\python.exe -m pytest tests/test_credential_vault.py tests/test_google_oauth.py tests/test_migrations.py tests/test_integrations.py tests/test_integration_framework.py tests/test_config.py -q
48 passed
```

Coverage includes AES-GCM round trips and AAD tampering; missing/invalid keys; workspace-scoped storage and actor checks; settings/secret redaction; key rotation; local credential deletion; OAuth provider/scope/redirect/user checks; hashed state; PKCE challenge/verifier matching; expiry and replay rejection; Google token response scope validation; refresh and reauthorization handling; remote-revoke failure preserving credentials; migration from a simulated revision-0008 SQLite schema and complete SQLite upgrade/downgrade; and existing registry/Slack regression tests. Provider HTTP responses are mocked.

The full local suite was also run:

```text
.\.venv\Scripts\python.exe -m pytest -q -rs
132 passed, 3 skipped in 18.38s
```

Skips were one opt-in billable Gemini Live integration call and two tests requiring `GEVAX_TEST_POSTGRES_URL`. No live provider call, OAuth grant, PostgreSQL migration test or remote database availability check occurred.

## Remaining gaps and next milestone

- Add authenticated local-only API routes to start OAuth and handle the callback, with exact loopback/CORS/CSRF behavior and safe redirects. Commit single-use state before exchanging the code; callback pages must not include third-party scripts that can see OAuth query parameters.
- Add actual Google API list/search handlers and capability manifests only after OAuth configuration, scope checks, credential injection, connection health, approval snapshots and local tests are integrated. Calendar writes need separate scopes and explicit approval; Gmail/Drive/Docs stay unavailable.
- Add workspace-scoped audit actor propagation for token lifecycle calls, scheduled expired-state cleanup, connection health checks and rate-limited refresh behavior.
- Run schema comparison and migration tests on an isolated PostgreSQL database before considering a migration review. The actual Supabase database must remain untouched until the user separately approves the reviewed migration plan.
- Decide managed secret/key service before any public deployment; Phase 9 application authentication is still required before multi-user exposure.

### Next step

Review this migration and the exact OAuth callback/API contract first. Then obtain Google Cloud configuration manually, keeping the client ID/secret on the user's machine. Do not apply migrations or start external OAuth until those review/configuration gates are satisfied.
