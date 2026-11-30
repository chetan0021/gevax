# GEVAX Core Product Completion — PS1 + PS2 + PS3

**Project:** Gemini Enterprise Voice Automation eXecution  
**Tagline:** From Conversation to Execution  
**Validation date:** 2026-11-30

## Current outcome

The local product now has real multilingual embedding inference, real PDF/DOCX/TXT/Markdown extraction and indexing, a backend workflow approval-to-execution path that persists a workspace task, and an editor workflow map that updates from node and connection edits. Automated regression tests pass.

The core is **partially validated, not fully hackathon-demo certified**. This run could not complete a real Gemini Live provider round trip because the configured WebSocket proxy refused the connection before reaching Google. Browser microphone/audio, live interruptions/reconnect, native Google grounding, and visual browser QA remain unverified. No Supabase migration or schema change was run.

## PS1 — Knowledge intelligence

- Supported ingestion paths were exercised through the real API with an isolated in-memory SQLite database: TXT, DOCX, Markdown and PDF. All four uploads reached `ready`, using the installed parsers and actual local FastEmbed model inference. Uploaded binaries were not retained.
- The real model was `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, producing 384-dimensional vectors. Existing vectors from the earlier English-only model require document reindexing before search; the service now explains that mismatch.
- The repeatable synthetic evaluation is [knowledge_retrieval_evaluation.json](../tests/data/knowledge_retrieval_evaluation.json), run with `python scripts/evaluate_knowledge_retrieval.py`.

| Metric | Observed result |
| --- | --- |
| Queries | 12 English, Hindi, Hinglish and code-switched queries over three synthetic English policies |
| Raw top-1 expected document | 11 / 12 (91.7%) |
| Results returned above the configured 0.12 score threshold | 11 / 12 |
| Correctness among returned results | 11 / 11 (100%) |
| Abstentions | 1 / 12; the weak candidate scored 0.057 and was suppressed |
| Local query embedding latency | Median 7.46 ms; p95 8.34 ms for the latest repeat run |

These are small synthetic retrieval measurements, not accuracy claims for a real enterprise corpus. Latency excludes model load, database and provider time. The corpus, script and result details are in the [PS1 report](GEVAX_PS1_KNOWLEDGE_INTELLIGENCE.md).

## PS2 — Workflow automation

- The isolated backend end-to-end check validated a structured workflow, saved its immutable version, created an approval request, approved it as a separate workspace owner, executed it, and verified the new task in `/v1/tasks`.
- Workflow generation and validation continue to reject incomplete/unsupported proposals under automated tests. This run did not send a prompt to the live workflow-generation model, so natural-language generation quality is not measured here.
- Slack timeout/network/server errors now become `outcome_uncertain` when the provider may have accepted an action. The execution history instructs users to check the destination before retrying; it does not report false success.
- The editor now has a live SVG map of nodes, condition branches and explicit connections in addition to its editable node/connection controls. The map derives from current form values and preserves the existing workflow API contract.

## PS3 — Voice experience and current information

- Existing native audio-to-audio Gemini Live architecture is preserved. The normal test suite still covers mocked audio, transcript, turn, interruption and resumption events.
- One real provider audio smoke test was attempted with the configured model and key. It failed with `Connection refused` at the local WebSocket proxy before contacting Google. No provider output or usage resulted, and the same failure was not retried.
- Microphone permission, physical audio, spoken Hinglish, interruption while speaking, long-session stability and reconnect behavior need a browser with working access to the local application. The computer-use bridge was unavailable in this run.
- When `GEVAX_SEARCH_ENABLED=true`, GEVAX now uses Google's built-in `google_search` tool if no Tavily key is configured; if a Tavily key exists, the Tavily connector is selected. Live grounding metadata is sanitized and forwarded to the UI source list without replacing audio. Search is currently disabled in local configuration, and no Google grounding request was made because project billing/credit coverage could not be established.
- Official Google documentation confirms Search support for `gemini-3.8-live` and documents the Live session tool shape: [Live API tools](https://ai.google.dev/gemini-api/docs/live-api/tools), [model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live). Google says a prompt may perform multiple Search queries and current project billing/allowance determines charges; see [pricing](https://ai.google.dev/gemini-api/docs/pricing).

## Verification record

- Dependency install: `python -m pip install -e .` succeeded after allowing package-index access. The existing `.venv` now includes `pypdf`, FastEmbed and ONNX Runtime. The public embedding model was downloaded anonymously after the machine's stored Hugging Face login was found to be expired; no credential value was inspected or changed.
- Latest full suite after the native grounding fallback changes: **134 passed, 3 skipped**. Focused voice-engine, knowledge API and integration coverage also passed (**28 tests**). Skips are one opt-in live Gemini test and two PostgreSQL integration tests requiring a separate test database URL.
- Ruff on changed Python voice files, `node --check` on both frontend modules, and `git diff --check` passed.
- Local isolated API smoke checks returned HTTP 200 for page/assets, `/healthz`, `/readyz`, task/integration routes and OpenAPI. A separate workflow E2E used no remote database.
- `requirements.lock` has been regenerated from the current development environment with the editable project set to local `-e .`; it does not point at the Git remote.
- Local Alembic head: `0009_secure_connections`. Remote migration status was not checked during this work. No Alembic upgrade/downgrade, Supabase DDL, reset or remote database write was performed.
- The CUA bridge reported local browser access unavailable, so HTTP/JavaScript validation is not a screenshot-based visual or browser interaction check.

## Demo sequence to run when browser/provider access is available

1. Start GEVAX against the local development database only. Confirm `/readyz` and open the page on `127.0.0.1`.
2. Upload an English-language policy and wait for its document status to become `ready`.
3. Ask in Hinglish or Hindi about one specific policy fact. Check the visible source reference and verify that weak or missing evidence produces an abstention.
4. Ask for a workflow using that policy. Resolve clarifications, inspect the generated workflow map and parameters, save a version, and request explicit approval.
5. Approve the exact version and execute a harmless workspace-task action. Verify the task appears and the execution history records its actual result.
6. Enable current Search only after checking the Google project’s billing/credits view. Then ask a time-sensitive question and verify that returned source links appear.
7. For PS3 judging evidence, repeat with a live microphone: English, Hinglish, a Hindi query, a spoken correction, a mid-answer interruption, and a forced reconnect. Record first-audio latency and outcomes; this must be measured in the real browser/provider environment.

The app remains development-only while the final authentication phase is deferred. This report does not claim production security, remote migration readiness, live Google Search verification, or acoustic quality results.
