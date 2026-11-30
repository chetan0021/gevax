# GEVAX Phase 7B Independent Security Review

**Review date:** 2026-11-30  
**Scope:** Read-only local source, test, migration and official Google documentation review.  
**Safety:** No Supabase/remote database connection, migration application, OAuth authorization, provider API call, credential access, `.env` change, code change or existing-document change was performed. This new report is the only file created for this audit.

## Executive verdict

Phase 7B adds a useful local security foundation: an AES-256-GCM credential vault, short-lived one-use OAuth state with an encrypted PKCE verifier, token lifecycle service classes, and additive migration definitions. Local tests exercise these paths with isolated SQLite databases and mocked Google HTTP responses.

It is **not a working Google Calendar integration**. The application has no Google OAuth start/callback API routes, no Calendar connector registered in the integration registry, no Calendar capabilities, and no Calendar API read/write operation. The catalog explicitly reports Google Calendar as unimplemented. The OAuth code is therefore an unconnected service layer, not an end-user connection flow.

Migration 0009 is **not ready for remote application** based on this review. It was not tested against PostgreSQL, its parent 0008 is also pending locally, and the current baseline migration creates tables from the latest ORM metadata. This makes fresh-database tests poor evidence that historical PostgreSQL databases upgrade through the intended incremental schema. A separate PostgreSQL test database and read-only remote schema comparison are still required.

Workflow approval binding is good for the checked workflow version and the current integration snapshot, and the database uniqueness constraint prevents two committed executions for one approval. However, external effects happen before execution records commit. A process/database failure after an external service accepts an action can leave an unrecorded side effect and may permit a later retry. This needs durable execution/reconciliation work before describing the runner as robust for consequential external actions.

## Files inspected

- `src/gevax/credential_vault.py`
- `src/gevax/google_oauth.py`
- `src/gevax/integration_framework.py`
- `src/gevax/main.py`
- `src/gevax/config.py`
- `src/gevax/models.py`
- `src/gevax/services.py`
- `alembic/env.py`
- `alembic/versions/0001_initial.py`
- `alembic/versions/0007_approval_snapshot.py`
- `alembic/versions/0008_knowledge_chunks.py`
- `alembic/versions/0009_secure_integration_connections.py`
- `tests/test_credential_vault.py`
- `tests/test_google_oauth.py`
- `tests/test_integrations.py`
- `tests/test_migrations.py`
- `tests/test_migration_safety.py`
- `tests/test_api.py`
- `docs/GEVAX_PHASE_07B_SECURE_CONNECTION_MANAGER.md` (read for comparison; not treated as proof)

## Findings by severity

### High — Google Calendar OAuth and actions are not wired into the application

**Classification:** Not implemented.  
**Evidence:** `GoogleOAuthClient` and `GoogleConnectionTokenService` in `src/gevax/google_oauth.py` implement helper operations, but a route search found no OAuth routes in `src/gevax/main.py` or `src/gevax/voice_api.py`. `DEFAULT_REGISTRY` in `src/gevax/integration_framework.py` does not register a Google Calendar connector or capability; `tests/test_integrations.py` asserts that `google.calendar` is `implemented=False` with no capabilities. No Calendar REST operation, trusted token injection into such an operation, API connection health route, or approval-bound Calendar action exists.

**Practical risk:** Users cannot connect Google Calendar or execute a Calendar workflow. Do not present Google Calendar as integrated or executable. The existing OAuth service tests verify helper behavior only.

### High — PostgreSQL migration compatibility and remote schema equivalence are unverified

**Classification:** Not tested.  
**Evidence:** Migration tests use isolated SQLite. `tests/test_postgres_integration.py` skips unless `GEVAX_TEST_POSTGRES_URL` is explicitly configured. No PostgreSQL test was run and no remote schema was inspected. Migration 0009 depends on 0008. `alembic/versions/0001_initial.py` calls `Base.metadata.create_all()` using the *current* ORM metadata, so a fresh database can already contain fields/tables that 0008/0009 are intended to add; those migrations then mostly take their “already exists” paths. The historical 0009 test constructs only a minimal SQLite schema and does not demonstrate the full historical chain on PostgreSQL.

**Practical risk:** A passing fresh SQLite migration test does not show that an existing Supabase schema can be safely upgraded, or that a fresh database and an old database at the same Alembic head have equivalent constraints, defaults and indexes. Do not apply 0008/0009 to Supabase based on these tests.

**Required remote comparison checklist (read-only first):**

1. Confirm the actual database revision and all local heads without running upgrade/downgrade.
2. Compare `tool_integrations` columns, nullability, defaults, `uq_tool_integrations_id_workspace`, and existing `(workspace_id, tool_key)` uniqueness.
3. Compare `integration_credentials` primary key, composite workspace/connection FK with `ON DELETE CASCADE`, credential-kind check, unique `(integration_id, credential_kind)`, and workspace index.
4. Compare `oauth_transactions` primary/foreign keys, unique `state_hash`, expiry indexes, JSON type/defaults and timestamp nullability.
5. Compare 0008 knowledge document additions, composite FK, checks, uniqueness and indexes.
6. Run the complete chain on a disposable PostgreSQL database and compare resulting metadata with ORM metadata before considering the production project.

### High — Workflow side effects can outlive their execution record

**Classification:** Verified issue in execution transaction design.  
**Evidence:** `execute_workflow()` in `src/gevax/services.py` dispatches capabilities (including an external Slack request) while the database transaction is open, then records the step and commits the execution only after the loop. Its outer exception handler rolls the database transaction back. The Slack capability declares `idempotency="not_safe"` in `src/gevax/integration_framework.py`.

**Practical risk:** If a provider accepts an action and the process exits, the DB commit fails, or an unexpected exception occurs before commit, the external effect may have happened while the execution/step record is rolled back. A later retry can repeat the action. The unique `Execution.approval_id` constraint prevents a second *committed* execution, but cannot protect a side effect whose first execution transaction rolled back.

**Follow-up:** Before consequential integrations, persist a durable execution/step claim before network dispatch, use provider idempotency keys where available, record an explicit `unknown/reconciliation_required` result when outcome is uncertain, and test process/commit failure after provider acceptance.

### Medium — Google PKCE support for this web-server client remains externally unconfirmed

**Classification:** Requires external confirmation.  
**Evidence in code:** `GoogleOAuthClient.authorization_url()` sends `code_challenge` and `code_challenge_method=S256`; `exchange_callback()` sends the decrypted verifier to the token endpoint. State and verifier generation/persistence are separately tested. No live Google authorization or token exchange was performed.

**Official documentation checked 2026-11-30:** Google’s Web Server Applications guide documents server-side OAuth with a confidential web client, exact redirect URIs, `state`, code exchange and offline refresh tokens, but the current page contains no `PKCE` or `code_challenge` instructions. Google’s Desktop Apps guide explicitly describes PKCE for installed/public clients. The best-practices page specifically calls out desktop PKCE and secure at-rest token storage, but does not establish PKCE compatibility for this web-server OAuth client. These pages neither confirm nor disprove the code’s web-client PKCE parameters. See [Google Web Server OAuth](https://developers.google.com/identity/protocols/oauth2/web-server), [Google Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app), and [Google OAuth best practices](https://developers.google.com/identity/protocols/oauth2/resources/best-practices).

**Practical risk:** The code assumes the web-client authorization and token endpoints accept these parameters. Before live authorization, obtain current Google confirmation or run a deliberate test with a non-production OAuth client after the callback route and safety controls exist. Do not infer web-server support from installed-app documentation.

### Medium — “Workspace policy revision” is a constant, not a checked policy

**Classification:** Verified issue / not implemented.  
**Evidence:** `integration_snapshot()` in `src/gevax/services.py` writes `"workspace_policy_revision": "v1"`. There is no corresponding persisted policy object/revision read in the snapshot function. The snapshot does include node parameters, capability version, connection ID/revision/status, provider metadata and granted scopes.

**Practical risk:** This field does not invalidate approvals when an actual workspace policy changes. No mutable policy implementation was found, so current policy change behavior cannot be tested. Remove the implication that this constant provides policy binding or implement a real policy revision before adding workspace policies.

### Medium — OAuth callback/session transaction behavior needs a route-level contract

**Classification:** Verified design risk; not tested through an API route.  
**Evidence:** `exchange_callback()` calls `session.commit()` immediately after claiming one-time state and before contacting Google. This usefully prevents replay after a provider failure, but it also commits any other pending work on a reused session. The caller contract is undocumented and no callback route exists. `OAuthStateService.consume()` obtains the transaction through state hash/provider/redirect and returns workspace and initiator for the caller to use.

**Practical risk:** A future callback handler must isolate the state-claim transaction from unrelated changes, ensure it uses returned workspace/initiator only after state validation, and make token persistence/audit atomic in a separate transaction. A service-only unit test does not prove the callback boundary is safe.

### Medium — Reauthorization state can be lost if exception handling rolls back

**Classification:** Verified issue in service semantics; no route currently invokes it.  
**Evidence:** `GoogleConnectionTokenService.refresh_connection()` changes the connection to `reauthorization_required` when Google returns `invalid_grant`, then re-raises. A caller that rolls back its session on exceptions will discard that status and revision change. No API caller was found to define whether it commits this error state.

**Practical risk:** Once wired, stale credentials could continue to appear connected or the UI may not learn that the user must authorize again. Persist the status transition in a deliberate transaction and add an API-level regression test.

### Low — One Google connection per workspace is the current data model

**Classification:** Verified limitation.  
**Evidence:** `ToolIntegration` has unique `(workspace_id, tool_key)`, and `save_authorized_tokens()` looks up the row by workspace plus `google.calendar`.

**Practical risk:** A workspace cannot connect multiple Google accounts/calendars independently. This is acceptable for a one-account pilot but should be an explicit product constraint before multi-account use.

## Credential vault assessment

| Control | Result | Evidence / limitation |
|---|---|---|
| AES-256-GCM and 96-bit nonce | Verified safe in code | `CredentialVault.encrypt()` uses an AESGCM key of exactly 32 bytes and a fresh 12-byte random nonce. |
| Ciphertext context binding | Verified safe in code | AAD includes workspace ID, resource/connection ID, and credential kind; tests reject moving ciphertext between these contexts. |
| Workspace ownership on load | Verified safe in code | `load()` queries using both integration and workspace IDs. `store()` verifies connection ownership and actor membership. |
| Key absence/invalid key behavior | Verified safe in code | Vault fails closed; no key generation or fallback occurs. |
| Plaintext exposure | Mostly verified safe in code | Secret settings, OAuth tokens, verifier/state wrappers suppress repr; API errors omit rejected request inputs; request logs omit query strings and do not log request bodies. No OAuth API response route exists today. `refresh_connection()` returns a plaintext access-token string to its internal caller, so future callers must never serialize/log it. |
| Rotation | Verified for one DB transaction; not operationally verified | Rotation decrypts and re-encrypts each row with the active key and updates key IDs. Caller must commit/rollback as a unit. Old key material must remain available until every row is re-encrypted and verified. No crash/recovery integration test or external key manager exists. |
| Key management | Requires operational work | AES keys come from environment-backed settings; the DB ciphertext and key are separate only if operators actually store them in distinct protected systems. No KMS/HSM/secret-manager integration, key backup/recovery drill, key rotation runbook, or multi-instance key synchronization is provided. Losing a key makes affected credentials unrecoverable. |
| Deletion/revocation | Verified behavior with limitation | Local credential rows are deleted only after provider revocation succeeds (or if no token exists); revocation failure preserves credentials for retry. No real Google revocation was tested. |
| Audit records | Verified in code/tests | Audit entries contain credential kind/key ID and lifecycle metadata, not token plaintext. |

## OAuth and PKCE lifecycle assessment

**Verified in local implementation/tests:** state and verifier use cryptographic randomness; state hash rather than raw state is stored; verifier is encrypted using workspace/transaction AAD; S256 challenge construction is correct; fixed redirect URI and provider/scope allowlists are enforced by service calls; transactions expire; a conditional update claims state once; malformed token data, scope expansion and non-Bearer tokens are rejected; tokens are stored encrypted; revocation failures preserve local data. Tests use a fake injected HTTP `post` function and do not contact Google.

**Not established:** Google web client acceptance of PKCE parameters; OAuth route authentication/session/CSRF policy; browser cookie/state binding; redirect response handling and code leakage controls in GEVAX; actual consent-screen/test-user configuration; live token refresh/revocation; Calendar API operations. Google’s documentation says to protect confidential client secrets and exact-match redirect URIs, and to handle refresh-token expiration/revocation. Google documents the configured `calendar.events.readonly` scope as read access to calendar events. Public use may require Google verification for user-data scopes. See [Calendar API scopes](https://developers.google.com/workspace/calendar/api/auth), [OAuth web-server guide](https://developers.google.com/identity/protocols/oauth2/web-server), and [OAuth best practices](https://developers.google.com/identity/protocols/oauth2/resources/best-practices).

## Approval and execution safety

**Verified safe controls:** approval is workspace-scoped; requester self-approval is rejected except for explicit development single-user mode; approval binds to an immutable workflow version/revision; execution reloads and revalidates the version; integration snapshot differences invalidate approval; execution is workspace-scoped; `UNIQUE(approval_id)` plus conflict handling prevents two committed runs for one approval. Snapshot values include each action’s capability/version/parameter revision and connection identity, revision, enabled/status, provider, account labels, granted scopes, connector version and health result.

**Issues/limits:** workflow snapshot enforcement is a preflight check; there is no lock spanning the subsequent external request, so disconnect/configuration changes may race it (TOCTOU). The workspace policy version is a constant as described above. No persisted execution claim is committed before external dispatch, so external side effects can outlive records on crash/commit failure. There are no safe automatic retries or cancellation semantics for external actions. These are acceptable limitations for the current local demonstration actions only if the UI keeps warnings clear and the app remains development-only; they are not a production execution guarantee.

## Migration 0008/0009 review

**Structure observed:** 0008 adds knowledge document metadata, a workspace/document composite key, chunk table, constraints and indexes. 0009 adds integration provider/account/scope/status/revision metadata, a workspace/connection unique pair, encrypted credential table with composite workspace FK and credential-kind check, plus OAuth transaction table with workspace/user FKs and state uniqueness/expiry indexes. Downgrade 0008 drops chunk data and added columns; downgrade 0009 drops encrypted credentials, outstanding OAuth state, indexes and added connection columns. The 0009 file explicitly warns that its downgrade deletes credentials/state.

**Verified safe within tested SQLite cases:** tests run a fresh isolated SQLite upgrade to head and downgrade to base; another SQLite case upgrades a hand-built legacy-ish schema through 0009 and checks columns/tables plus downgrade. Alembic tests use temporary paths and a process-level SQLite URL override. No remote DB was touched.

**Issues/limitations:** the base migration imports current models and creates all current metadata, so it is not an immutable historical baseline. Fresh-chain success does not exercise normal additive migration effects. 0008/0009 skip already-existing tables and do not comprehensively compare their full column/constraint definitions, so preexisting drift can be silently left behind. Downgrades are intentionally destructive to newly introduced credential/chunk data. PostgreSQL DDL behavior and equivalence have not been tested. No Supabase revision or schema status is asserted here.

## Existing integration regression

- `workspace.task.create` remains a first-party executable capability.
- `slack.message.send` remains registered and makes a real configured webhook request in runtime; its tests inject/mock the sender, so this audit did not send Slack traffic.
- Registry manifests and strict Pydantic input/output validation remain active.
- Approval gates and workspace-scoped lookup remain in the execution path.
- Google Calendar stays a catalog-only planned integration with no capabilities; the tests explicitly assert this. This is correct catalog labeling, not an integration regression.
- Tests cover error, workspace, approval, credential isolation, token mock responses and SQLite migration paths. No real external integration was contacted by this audit.

## PS1, PS2 and PS3 alignment

- **PS1 — Voice-Powered Enterprise Knowledge & Decision Agent:** Knowledge ingestion/retrieval and voice/agent foundations exist elsewhere in the repository; Phase 7B adds credential safety that may support future enterprise sources. Phase 7B itself adds no new knowledge provider integration and does not complete an enterprise knowledge agent.
- **PS2 — Voice-Driven Agentic Workflow Automation:** The strongest alignment. Existing workflow versioning, review, approvals, workspace-task execution and Slack webhook action are supported by the connection/approval foundations. External action durability and broader real integration coverage remain incomplete.
- **PS3 — Customer & Frontline Voice Agents:** No verified customer/frontline deployment capability is added here. No live customer channel, CRM, queue, telephony or production identity/security layer is established by this phase.

Do not award completion credit for OAuth helper methods, planned catalog entries, documentation or mocked provider tests as user-facing integrations.

## Safe local verification performed

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q -rs` | **132 passed, 3 skipped in 17.50s.** Skips: one billable Gemini Live test; two PostgreSQL integration checks require `GEVAX_TEST_POSTGRES_URL`. |
| `.venv\Scripts\ruff.exe check .` | **Failed with 3 existing import-order violations** in `alembic/versions/0004_phase6_version_validation.py`, `0005_execution_step_timestamps.py`, and `0006_workflow_version_changes.py`. No files were modified to fix them. |
| `.venv\Scripts\ruff.exe check src/gevax/credential_vault.py src/gevax/google_oauth.py alembic/versions/0008_knowledge_chunks.py alembic/versions/0009_secure_integration_connections.py tests/test_credential_vault.py tests/test_google_oauth.py tests/test_migrations.py` | **Passed.** |
| `git diff --check` | **Passed** (Git printed normal LF-to-CRLF working-copy warnings for preexisting modified files). |

The test suite used isolated test databases and mocked provider HTTP; no PostgreSQL test was executed. No live Google, Slack, Gemini, or Supabase request was made by the audit. Official documentation pages were retrieved as public read-only pages.

## Prioritized follow-up before live Google OAuth

1. Confirm Google PKCE compatibility for a confidential Web application client; otherwise choose the documented flow and threat model explicitly.
2. Implement authenticated/CSRF-safe OAuth start and callback routes, transaction isolation, callback error handling, safe redirect cleanup, token persistence, and workspace ownership enforcement.
3. Implement and register a read-only Google Calendar connector/capability; add health, token refresh/injection, scope checks, timeout/rate handling, and tests before claiming it is integrated.
4. Define the OAuth consent screen, authorized redirect URI, required Calendar API enablement, test users and scope verification plan; do not expose secrets in chat/source control.
5. Add API-level tests for callback replay, cross-workspace state, provider outage, `invalid_grant` state persistence, disconnect/revoke, and token non-disclosure.

## Prioritized checks before migration approval

1. On a disposable PostgreSQL instance, test both fresh installation and upgrade from the actual historical 0007 schema through 0008 and 0009.
2. Compare all relevant PostgreSQL columns, constraints, unique indexes, foreign keys, JSON defaults, timestamps and delete behavior against ORM metadata.
3. Inspect Supabase revision and schema read-only, and reconcile any drift before proposing an upgrade. Do not use the production Supabase project as the test database.
4. Review the baseline migration strategy so later ORM model additions do not silently alter what `0001_initial` means for new installations.
5. Preserve an explicit rollback/data-loss plan for credential and knowledge-chunk records; no rollback was attempted in Supabase.

## Final decisions

**A. Is Phase 7B safe to preserve as a local development foundation? — CONDITIONAL YES.** The cryptographic and workspace-bound storage helpers are locally tested, fail closed without keys, and do not create provider traffic on import. Keep it local and non-production; Google is not integrated, production key management is absent, and external action durability still needs work.

**B. Is migration 0009 ready for remote application? — NO.** No PostgreSQL migration test or remote schema comparison was performed; 0008 is also a parent dependency, and the dynamic baseline weakens the fresh SQLite evidence.

**C. Is Google Calendar OAuth ready for live authorization? — NO.** No start/callback routes or Calendar connector exist, and Google web-client PKCE compatibility remains unconfirmed in the current official Web Server OAuth documentation.

**Recommended next milestone:** resolve the PostgreSQL migration evidence first, then implement the minimal safe OAuth routes and a read-only Calendar capability as a separately approved scope. Do not begin the next GEVAX phase from this report alone.
