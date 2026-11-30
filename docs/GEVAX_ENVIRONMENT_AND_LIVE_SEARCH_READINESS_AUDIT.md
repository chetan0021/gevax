# GEVAX Environment and Gemini Live Search Readiness Audit

**Audit date:** 2026-11-30  
**Scope:** Read-only repository/configuration inspection and retrieval of current official Google documentation. No source code, frontend, tests, migrations, database, or `.env` files were changed. No database connection or Gemini provider call was made.

## Executive summary

- The project currently selects SQLite in both its application fallback and Alembic configuration. In the current shell, `GEVAX_DATABASE_URL` is unset; the project `.env` and `alembic.ini` both contain SQLite URLs. This explains why the earlier Alembic check used SQLite.
- The first stdin command that called bare `load_dotenv()` failed before connecting because `python-dotenv` could not discover a caller path for stdin. The later command explicitly loaded `.env`; that file currently selects SQLite, and Alembic printed `SQLiteImpl`.
- The local migration head is `0007_approval_snapshot`. The prior read-only SQLite inspection saw revision `0006_workflow_version_changes`; this is not evidence of the Supabase revision.
- GEVAX configures `gemini-3.8-live`. Current official Google documentation lists Google Search grounding as supported for this model and documents enabling it in Live session configuration. GEVAX does not currently enable the tool.
- The Live adapter forwards audio chunks and transcripts, but discards grounding metadata. The browser plays audio/transcripts but has no UI for sources or a “current web information” indication. Thus users may receive a spoken answer with no visible provenance if grounding were added without further work.
- Part A’s local source diagnosis is complete, but the actual Supabase revision remains unverified because the configured local file points to SQLite. Part B’s compatibility is verified, while implementation readiness fails because the tool and metadata/UI handling are absent.

## Part A — Environment and Supabase database configuration

### Environment-loading findings

`src/gevax/config.py` imports `load_dotenv` and calls `load_dotenv(override=False)` without a path. When imported in a normal Python process, `python-dotenv` searches for a dotenv file relative to the caller/current execution context. Since `override=False`, an existing process environment variable takes precedence over the `.env` file. `Settings.from_env()` then reads `GEVAX_DATABASE_URL`, falling back to `sqlite:///./gevax.db` when it is absent.

`alembic/env.py` does not use the application `Settings` object and does not call `load_dotenv`. It reads `GEVAX_DATABASE_URL` directly from the process environment; if absent, it uses `sqlalchemy.url` from `alembic.ini`. Therefore, application configuration and Alembic are separate consumers of the same setting, with different fallback behavior.

### Why the earlier command selected SQLite

The first command used `load_dotenv()` through stdin. That invocation failed with a `python-dotenv` `AssertionError` while trying to discover a `.env` path; it did not perform the database connection. In the later command, `.env` was explicitly loaded. The current sanitized inspection found:

- Process `GEVAX_DATABASE_URL`: unset.
- Project `.env` `GEVAX_DATABASE_URL`: set to a SQLite backend.
- `alembic.ini` `sqlalchemy.url`: set to a SQLite backend.

This means the current shell has no process-level override, and either dotenv loading or Alembic’s fallback selects SQLite. The previous output `SQLiteImpl` and revision `0006_workflow_version_changes` are consistent with that. The local Alembic head is `0007_approval_snapshot`.

This describes the environment at audit time. A prior shell/process may have differed; the historical command did not print variable provenance. No connection string, host, database user, password, or secret is included in this report.

### Safe, read-only Supabase revision check

The following command explicitly reads the project `.env`, selects its database URL over any inherited process value **inside the short-lived Python process**, verifies that the URL is PostgreSQL on a Supabase domain, prints only a sanitized identity, and only then asks Alembic to report the current revision. It fails closed without connecting if `.env` is missing the setting or currently points at SQLite. It does not edit `.env` or write to the database.

Run from the repository root in PowerShell:

```powershell
@'
import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv
from sqlalchemy.engine import make_url

env_path = Path(".env").resolve()
if not env_path.is_file():
    print("STOP: project .env file was not found.")
    raise SystemExit(2)

# Explicit path; read the intended value and make it the one Alembic sees.
values = dotenv_values(env_path)
selected = values.get("GEVAX_DATABASE_URL")
if not selected:
    print("STOP: GEVAX_DATABASE_URL is missing from the project .env file.")
    raise SystemExit(2)
load_dotenv(dotenv_path=env_path, override=True)
os.environ["GEVAX_DATABASE_URL"] = selected

try:
    url = make_url(selected)
except Exception:
    print("STOP: GEVAX_DATABASE_URL could not be parsed.")
    raise SystemExit(2)

host = (url.host or "").lower()
if url.get_backend_name() != "postgresql" or not host.endswith((".supabase.com", ".supabase.co")):
    print("STOP: project .env does not select a Supabase PostgreSQL database.")
    raise SystemExit(2)

print("Selected database: PostgreSQL; Supabase domain verified; credentials hidden.")

from alembic.config import Config
from alembic import command
command.current(Config("alembic.ini"))
'@ | .\.venv\Scripts\python.exe -
```

Then, separately, print the local migration head (this command does not inspect or connect to the database):

```powershell
.\.venv\Scripts\alembic.exe heads
```

Compare the database revision printed by `current` with local head `0007_approval_snapshot`. If `current` prints `0007_approval_snapshot`, the revisions match. If it prints `0006_workflow_version_changes`, the database is one revision behind. If the first command stops at validation, it has not connected; correct the local `.env` configuration yourself, then rerun the read-only check. Do not run `upgrade`, `downgrade`, reset, or manual SQL as part of this check.

### Part A status

- **PASS —** Environment loading, precedence, and the current SQLite selection were identified without displaying URL contents.
- **BLOCKED —** Supabase’s actual current Alembic revision is not known. The audit did not connect to any database, and the `.env` currently fails the Supabase/PostgreSQL preflight. Use the command above after the project `.env` points to the intended Supabase URL.
- **PASS —** Local head is `0007_approval_snapshot` (from prior local `alembic heads` inspection).

## Part B — Gemini Live Google Search grounding readiness

### Current implementation

- **Configured model:** `gemini-3.8-live` is the default in `src/gevax/config.py`; `GEVAX_GEMINI_LIVE_MODEL` can override it. The actual session gateway uses the configured model value.
- **Session configuration:** `src/gevax/voice_engine.py` configures audio output, input/output transcription, session resumption and compression, plus the GEVAX system instruction. It does not supply a `tools` entry or a Google Search tool declaration.
- **Google Search support:** Current official Google model and Live tool documentation says Search grounding is supported for `gemini-3.8-live`. It is a capability of the model/API, not a feature active by default. The official Live API guide shows enabling it with session config equivalent to `tools=[{"google_search": {}}]` while retaining `response_modalities=["AUDIO"]`.
- **Implementation state:** Search grounding is absent from the current GEVAX session configuration. It is not an incorrectly named/partially configured tool; it is not configured at all.

### Audio, metadata, citations, and frontend

The backend Live connection extracts streamed inline audio, input/output transcription, interruption/turn status, and session-resumption data into its `LiveEvent`. The WebSocket route relays audio bytes and transcript events to the browser. The browser schedules the received PCM audio for playback and renders conversation transcripts. This existing audio path can remain in place when enabling Search; the official Live tool example also uses an audio response modality.

The adapter does not currently extract `server_content.grounding_metadata` or represent search queries, source URLs/titles, or grounding-support/citation mappings in `LiveEvent`. The WebSocket route therefore cannot send grounding metadata to the UI. The frontend has no source list/citation display and does not mark an answer as using current web information. Text transcripts are persisted, but there is no persisted grounding provenance in the inspected voice-session path.

Google’s Live API reference defines an output-only `groundingMetadata` field on server content. The separate Search grounding guide explains source/citation metadata, but its examples are not a substitute for validating the precise Live response shape. Implementation should parse the Live server event actually exposed by the installed `google-genai` SDK, preserve both audio and metadata when they arrive separately, associate metadata with the correct completed turn, and handle absent/empty metadata without fabricating citations. Citation formatting should follow the official Search grounding guidance and terms.

### Safety, timeout, interruption, and reconnect considerations

- Existing code already stops/clears playback on interruption, handles the Live interruption marker, and attempts session resumption with transcript-history fallback. Search responses must not break those behaviors; an interrupted turn should not leave stale sources attached to the next answer.
- A web lookup can add variable response delay. The voice status must continue to communicate that the assistant is working, and network/search failures should produce a useful voice/text failure rather than an invented “current” answer.
- The inspected bridge has a bounded receive poll and reconnect behavior, but no explicit grounding-specific timeout, retry policy, or source persistence. Avoid blindly replaying an interrupted search request because it could cause duplicate search queries/cost.
- Treat source URLs and search metadata as untrusted external data: validate allowed URL schemes before rendering links, escape titles/text, avoid logging sensitive user transcript content, and never treat a grounded answer as authorization to execute a workflow.
- The Live API is documented as a stateful WebSocket API and supports interruption. Google Search is a built-in server-side Live tool, distinct from GEVAX client-side function calls. Existing user safety language says the voice assistant itself does not execute actions.

### Pricing and usage

The current official Gemini API pricing page lists Search grounding for the Gemini 3.8 Live model group as supported on the free tier; the paid-tier row gives 5,000 search requests per month shared across Gemini 3+ models, then $14 per 1,000 requests, with a default daily cap of 1,500 requests per project. Google’s pricing note says one prompt may cause one or more Search queries and each performed query is charged. Eligibility, account billing state, and limits can change; check the linked live pricing page and the project’s AI Studio/API billing view before enabling this in a paid project. Normal model/audio token pricing may also apply separately.

No Google account authorization, key validation, or provider call was performed. Pricing above is documentation-reported, not a measurement of GEVAX usage.

### Part B status

- **PASS —** Official current documentation confirms Google Search grounding is supported by the configured `gemini-3.8-live` model, and documents adding it to Live session configuration while requesting audio output.
- **FAIL —** GEVAX does not enable Google Search grounding, does not carry grounding metadata through its backend contract/WebSocket, and does not display citations or a current-web indicator.
- **BLOCKED —** Runtime behavior, source availability, latency, pricing on the user’s particular account, and metadata delivery for the installed SDK/model/API combination were not tested because this audit prohibits provider calls and authorization.

## Recommended implementation scope (requires approval)

1. Add an explicit, backend-side Google Search tool option to the Live session config for `gemini-3.8-live`, behind a development setting or feature flag with a clear cost notice.
2. Extend the Live event contract and backend WebSocket message format to preserve output-only grounding metadata and correlate it to a specific assistant turn, without dropping streamed audio.
3. Add a safe, accessible source display to the frontend and an explicit “using web sources”/“current information” indicator. Display only source metadata received from the provider; do not invent links or citations.
4. Ensure Search failure, missing metadata, interruption, reconnect, and duplicate/retry paths are explicit and testable. Preserve current audio playback, transcripts, session resumption, and the no-execution voice boundary.
5. Add mocked unit/API tests for config, metadata, separate metadata/audio chunks, missing/empty metadata, source URL validation/escaping, interruption, reconnect, and provider errors. Add a clearly opt-in real-service test only after local credentials and billing/limits are understood.
6. Measure time-to-first-audio and total turn latency with and without a search-needed prompt; record the Search query counts/costs available from official provider reporting.

## Official documentation checked live on 2026-11-30

The following are current official Google pages retrieved during this audit. Google’s `ai.google.dev` documentation pages redirect to the current Google AI Studio documentation host; links below retain the public documentation URLs.

1. [Tool use with the Live API](https://ai.google.dev/gemini-api/docs/live-api/tools) — states Search is supported for Gemini 3.8 Live and shows an audio Live session with `tools=[{'google_search': {}}]`.
2. [Gemini 3.8 Live model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live) — confirms the model code, text/audio support, Live API support, and Google Search grounding support.
3. [Live API WebSockets reference](https://ai.google.dev/api/live) — documents Live server-content fields including output-only `groundingMetadata`, transcription, interruption, and turn completion.
4. [Grounding with Google Search](https://ai.google.dev/gemini-api/docs/grounding) — describes real-time web grounding and citations. The inspected examples use the Interactions API; do not assume those examples’ exact response envelope applies to Live.
5. [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing) — includes the Gemini 3.8 Live Search grounding pricing/limits and per-query billing note.

## Evidence and limitations

- Repository inspection covered `src/gevax/config.py`, `src/gevax/voice_engine.py`, `src/gevax/voice_api.py`, `src/gevax/static/app.js`, Alembic configuration/environment, and the relevant voice tests.
- A sanitized, read-only configuration inspection classified the process environment as unset and the project `.env`/`alembic.ini` backends as SQLite. It printed no URL fragments or credentials.
- No test suite was run for this audit. Existing tests inspected include mocked voice event/audio/transcript/interruption/resumption coverage and an opt-in real Gemini integration test. There is no Google Search grounding test coverage.
- No database connection, database read/write, migration, provider call, credential inspection/output, or external account action occurred.

## Post-audit update — implementation and migration state (2026-11-30)

This audit was originally a read-only snapshot. Subsequent work changed both the migration state and voice tool implementation:

- During a local migration-test run, the intended temporary SQLite URL was not inherited by Alembic. The configured `.env` was loaded and a forward migration ran against Supabase. This was not intentional; the incident is documented in the [Supabase configuration report](GEVAX_SUPABASE_CONFIGURATION_AND_REVISION_REPORT.md). A read-only follow-up confirmed remote revision `0007_approval_snapshot` and the six additive columns. No further remote writes were made.
- The local migration test now sets its SQLite URL explicitly in the process environment before calling Alembic.
- GEVAX does not enable native Gemini Google Search grounding. Google’s current pricing text is ambiguous for the Live model relative to the general Free Tier tool table, and individual queries can be billed. Under the no-billing requirement, optional Tavily basic search is implemented behind an off-by-default flag and backend-only key. Open-Meteo weather lookup is implemented without a key, subject to its free, non-commercial terms.
- The Live session now declares two non-blocking function calls when configured, processes results on the backend, relays the result to Gemini and displays safe source links. This keeps the existing microphone/audio/transcript/resumption path.
- These provider integrations have mocked coverage only. No live Tavily/Open-Meteo test, real search query, Gemini tool round-trip, or physical microphone test has been performed as part of this update.
- A single live Open-Meteo request was attempted from this terminal. It failed before reaching the provider with an `httpx.ConnectError` through the configured proxy, so current weather retrieval from this execution environment is **BLOCKED**. No repeated request was made.

See [GEVAX free-resource search and weather documentation](GEVAX_FREE_RESOURCES_AND_SEARCH.md) for current setup, limits and tests.

## Authorized implementation update — 2026-11-30

- Google Search grounding is now implemented as an optional fallback in the Gemini Live gateway. With `GEVAX_SEARCH_ENABLED=true`, a configured Tavily key selects the existing Tavily function; with no Tavily key, GEVAX declares Google's built-in `google_search` tool. The setting remains false in the current local configuration.
- The Live adapter now extracts supported `grounding_metadata` fields (search queries and safe HTTP(S) source titles/URLs) and emits them through the same WebSocket event path while leaving streamed audio intact. The frontend labels the source provider and renders returned links. No source is invented when metadata is missing.
- Current official Google Live tool documentation confirms the configured `gemini-3.8-live` model supports Search and shows the `{"google_search": {}}` session configuration. Google pricing says actual grounding may execute one or more queries and charges may apply depending on the account's tier/allowance. The local flag was not enabled and no Google Search request was made.
- Unit tests now cover native tool configuration, grounding metadata extraction, and rejection of non-HTTP(S) sources. Focused tests passed; the full suite subsequently completed with **134 passed, 3 skipped**.
- A separate one-request real Gemini Live audio smoke test was authorized and attempted. The local WebSocket proxy returned `Connection refused` before the connection reached Google; this is a network blocker, not a model/API response, and no provider usage occurred. No repeated attempt was made.
- Actual local PS1 validation now includes real FastEmbed inference, all four document formats, and a 12-query synthetic multilingual ranking set; results are recorded in [the PS1 implementation report](GEVAX_PS1_KNOWLEDGE_INTELLIGENCE.md). Browser audio/acoustic behavior remains unverified because the local browser bridge was unavailable.
