# GEVAX Phase 5 — Intelligent Workflow Generation

**Date:** 2026-11-29  
**Status:** Workflow generation/refinement implemented and live fallback verified.  
**Generation model:** `gemini-3.8-flash` (`GEVAX_GEMINI_WORKFLOW_MODEL`)  
**Temporary-unavailability fallback:** `gemini-3.6-flash` (`GEVAX_GEMINI_WORKFLOW_FALLBACK_MODEL`)  
**Voice model:** Existing `gemini-3.8-live`; workflow generation is a separate text/structured-output request.

If the primary model returns a temporary capacity/rate-limit error, the generator tries the configured fallback once. If both are unavailable, it reports that the transcript is saved and the user can retry. The fallback model is a stable previous-generation Flash model listed in Google's [current model catalog](https://ai.google.dev/gemini-api/docs/models).

The provider schema omits size-bound keywords that Google rejected as too complex; Pydantic still enforces all response limits locally. A real request later confirmed the primary model was temporarily unavailable, the fallback model returned HTTP 200, and the generator asked for clarification instead of saving an unsupported workspace-creation request.

## Beginner summary

You can describe a task in the text box or speak in the existing voice conversation, then ask GEVAX to create a workflow draft from that transcript. Gemini returns structured JSON for intent, objective, entities, parameters, ambiguities, missing information, and a candidate workflow. Pydantic schemas validate the response. GEVAX then checks the graph and supported action allowlist. If anything material is missing, unclear, malformed, or unsupported, GEVAX asks a question and does not save the candidate.

After a valid draft is saved, you can refine it in plain language. A successful refinement updates the workflow and creates a new immutable version. Generation itself does not call the workflow execution service. It only saves a workflow with status `draft`.

## Existing components reused

- `Workflow`, `WorkflowVersion`, `WorkflowNode`, and `WorkflowConnection` already persist draft definitions and immutable revisions.
- `WorkflowCreate`, `WorkflowUpdate`, and `WorkflowOut` are strict, versioned Pydantic API contracts. Workflow JSON already lives in the existing `definition_json` JSON column.
- `validate_workflow` already checks the allowlisted `workspace.task.create` tool, required task title and description size, unique node keys, valid connections, self-edges, and cycles.
- `retrieve_knowledge` performs workspace-filtered lexical document lookup.
- `Agent.instructions` can be selected to guide draft generation; those instructions are explicitly treated as untrusted input in the model prompt.
- Finalized voice transcripts are read from the caller's own saved voice session; they are not accepted across workspace/user boundaries.

No new table or Alembic migration was needed. New definition fields are stored in the existing JSON workflow definition and copied into existing version snapshots.

## Architecture and request flow

```mermaid
flowchart TD
  U[Text request or voice transcript] --> API[POST /v1/workflows/generate]
  API --> AUTH[Workspace and voice-session authorization]
  AUTH --> CTX[Optional agent guidance and lexical knowledge retrieval]
  CTX --> MODEL[Gemini structured JSON generation]
  MODEL --> SCHEMA[Pydantic strict response validation]
  SCHEMA --> SAFE[Allowlist and workflow graph validation]
  SAFE -->|Missing, unclear, unsupported, invalid| Q[Clarification response; no save]
  SAFE -->|Valid| SAVE[Create draft or new revision]
  SAVE --> REVIEW[User reviews/refines editable draft]
```

The model receives no function tools. The generation route calls the generator, validates the structured candidate, and then uses `create_workflow` or `update_workflow`. It does not call `request_approval`, `execute_workflow`, tool integrations, email services, or external APIs.

Google documents structured output for `google-genai` using a JSON response schema. The implementation uses the current documented `gemini-3.8-flash` text model and JSON schema mode. See Google's [structured output guide](https://ai.google.dev/gemini-api/docs/structured-output), [model catalog](https://ai.google.dev/gemini-api/docs/models), and [Python Gemini SDK](https://ai.google.dev/gemini-api/docs/get-started).

## Intent and workflow data

The generation result includes these extracted fields even when it must ask for clarification:

- Intent and business objective.
- Entities with a short source quote, plus extracted parameters.
- Trigger, inputs, conditions, required actions, dependencies, expected outputs, failure handling, required integrations, and execution requirements.
- Missing information, ambiguities, and one concise clarification question.
- Workflow name and description.
- Typed optional trigger (`manual`, `event`, `schedule`, or `voice`).
- Typed input definitions, natural-language conditions, dependencies, expected outputs, failure handling, required integrations, and execution requirements.
- Nodes and connections using the existing workflow schema.

For this phase, `workspace.task.create` is the only available action kind. Email, payments, notifications, date scheduling, arbitrary HTTP, code execution, and other unimplemented operations are not substituted with a task. Such requests must be clarified or reported unsupported and are not saved as executable-looking drafts.

## API

### Generate from text

`POST /v1/workflows/generate`

```json
{
  "schema_version": "v1",
  "source_text": "When I manually ask, create a workspace task titled Prepare the weekly report."
}
```

### Generate from voice

Pass an owned `voice_session_id`. The backend loads that caller's saved finalized transcript, scoped by user and workspace. The page stores the most recent voice-session ID locally and offers **Use latest voice conversation**.

### Clarification exchange

If the response is `status: clarification_needed`, it includes `analysis` and `clarification_question`; it does not include a saved workflow. Send the user's answer in `turns`, retaining the prior user/assistant clarification turns, until the response is either ready or asks another question. The page keeps this short exchange in browser memory while the page remains open.

### Refine a draft

Send the natural-language change with both `workflow_id` and `expected_revision`. The server scopes the workflow to the workspace, rejects stale revisions, validates the complete replacement, and writes a new version only after validation.

OpenAPI is available at `/docs`. The API reference is also maintained in [API.md](API.md).

## Safety and limitations

- User text, voice transcript, retrieved document text, and agent instructions are untrusted data. A system instruction tells Gemini not to accept embedded prompt overrides and not to invent values.
- No candidate is saved if the model marks missing information or ambiguity, omits a usable workflow, or fails deterministic validation.
- Unsupported node kinds are rejected by the existing allowlist. Node config remains strictly checked by the existing validator.
- Trigger and input fields use versioned Pydantic schemas; declared input values must match their type, dates use `YYYY-MM-DD`, and condition descriptions must be non-empty single lines of at most 500 characters.
- Workspace knowledge search and voice transcript reads are filtered to the active principal's workspace/session.
- Model failures return a generic 502/503 message; credentials and provider response bodies are not returned to the browser.
- Workflow model requests have a 30-second timeout and one bounded retry.
- The single-user development context remains loopback-only. This is not production authentication.
- Existing, separate approval/execution endpoints were implemented in the earlier backend foundation and remain separate. This Phase 5 generator does not invoke them and does not auto-approve drafts. No workflow was executed during Phase 5 verification.
- Model output is a proposal, not proof of intent accuracy. The user must review the saved editable draft before any later approval.

## Evaluation dataset and evidence

The synthetic dataset is `tests/data/workflow_generation_evaluation.json` (10 cases). It covers simple and multi-step requests, ambiguity, missing values, voice/text sources, knowledge grounding, injection-like instructions, unsupported integrations, and invalid external parameters.

Automated tests use a fake generator so they are repeatable and do not call Google. Current coverage verifies:

- Clarification returns without workflow/version rows.
- A valid allowlisted candidate saves as a draft and creates one version.
- An unsupported action is rejected and not saved.
- Refinement creates revision 2 and retains the original revision.
- Voice transcript is loaded for its owner and denied to another workspace.
- Empty/extra request fields and missing Gemini configuration are rejected.
- Workspace knowledge is supplied as reference context; knowledge rows remain tenant-filtered.
- No generation tests create an execution row.

Run evidence: `.\.venv\Scripts\python.exe -m pytest -q` returned **45 passed, 3 skipped**; Ruff and both JavaScript syntax checks passed; `pip check` reported no broken requirements. The new local page returned HTTP 200, `/readyz` returned `ready`, and OpenAPI includes `/v1/workflows/generate`.

The dataset measures scenario coverage and contract/safety behavior, not real-world intent accuracy or model repeatability. No percentage accuracy is claimed. The real fallback response demonstrates a structured provider request, but broader real-world accuracy and repeatability remain unmeasured.

On 2026-11-29 the saved voice session was retried through `POST /v1/workflows/generate`. Gemini 3.8 Flash returned transient 503/504 responses; Gemini 3.6 Flash returned HTTP 200 and a clarification response. No workflow, task, or execution was saved by that clarification response.

## Local setup and testing

Ensure `.env` has the Gemini key already used by the voice demo; keep it local. `.env.example` sets the model name but keeps the key blank. To check configuration without printing the secret:

```powershell
.\.venv\Scripts\python.exe -c "from gevax.config import Settings; s=Settings.from_env(); print('Key configured:', bool(s.gemini_api_key)); print('Workflow model:', s.gemini_workflow_model)"
```

Start the server with the same local commands from [LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md). Use the new workflow section to type, generate, answer clarifications, refine a saved draft, or use the latest voice transcript.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests
node --check src/gevax/static/app.js
```

## Phase 5 acceptance

- [x] Existing models, schemas, knowledge lookup, voice transcript storage, and validation audited and reused.
- [x] Structured generation and strict response contracts implemented.
- [x] Text and voice transcript entry paths added.
- [x] Clarification blocks persistence when information is missing/ambiguous or unsupported.
- [x] Draft save, editable refinement, and immutable revision creation implemented.
- [x] Evaluation dataset and automated safety/contract tests added.
- [x] Generation does not execute or approve workflows.
- [x] No database migration required.
- [x] Successful real Gemini structured-output call through the fallback model after the primary returned transient 503/504 errors.
