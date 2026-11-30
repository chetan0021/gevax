# GEVAX Free Resources, Voice Search, and Weather

**Status:** Optional search is implemented but remains off in local configuration. When enabled, GEVAX uses the backend-only Tavily function if a Tavily key is configured; without that key, it uses Gemini Live's built-in Google Search grounding and relays returned grounding source links to the page. The native tool path has unit coverage, but no live grounding call has been made. One short real Gemini Live audio smoke test was attempted and failed before reaching Google because the configured WebSocket proxy refused the connection. A live browser visual test was unavailable because the desktop browser bridge could not access the browser.

## Free-resource policy

GEVAX keeps its existing Python/FastAPI/SQLAlchemy/Alembic stack and uses the configured Gemini Live model. Search stays off unless `GEVAX_SEARCH_ENABLED=true`. If enabled, a configured Tavily key selects the existing backend search connector; otherwise GEVAX configures Google's built-in Search tool on the Live session. Google's current documentation lists Search support on the configured model, but search queries may incur charges depending on account tier and allowance. The feature flag stays off until the project owner chooses to enable it after checking the current project billing/usage view.

| Capability | Provider | Configuration | Free-tier limits and caveats |
|---|---|---|---|
| Current public web search | Gemini Google Search grounding, or Tavily basic search | Off by default. Set `GEVAX_SEARCH_ENABLED=true`; Tavily is used only if its backend key is present | Google says a prompt can run one or more searches and pricing depends on project tier and current free allowance. Tavily has its own account quota. Check live provider usage/pricing before enabling. |
| Current weather and tomorrow forecast | Open-Meteo geocoding + forecast APIs | No key; enabled by default | Free endpoint is for non-commercial use only, with published daily/hourly/minute limits and CC BY attribution. No uptime guarantee. GEVAX asks for a city and clarifies ambiguous place names. |
| Speech conversation | Existing Gemini Live connection | Existing backend key/model settings | Existing Gemini model quotas still apply. This change does not increase those quotas or activate billing. |

If the project is used commercially, do not use Open-Meteo’s free endpoint; its terms require a commercial-use plan for commercial use. A hackathon prototype is treated here as non-commercial evaluation. Recheck provider terms before public or commercial use.

## What happens during voice chat

1. Gemini receives the existing microphone stream and decides whether a current-information lookup is needed.
2. For built-in Google Search grounding, Google handles search inside the Live session. When the optional Tavily key is configured instead, the backend executes `web_search`; weather uses `get_weather`. Provider credentials remain on the backend.
3. Returned source URLs are restricted to HTTP/HTTPS with a hostname and no embedded credentials. Titles and snippets are rendered as text, not HTML.
4. Weather requests use the city supplied by the user; the backend does not inspect or guess the user's physical location.
5. Structured tool results are sent to the Live session as function responses. Gemini continues the spoken conversation. Lookup failures are returned as errors so the model can tell the user that current data is unavailable.
6. A new speech turn cancels pending lookups and clears old source links from the screen. Live sessions keep the existing transcript persistence behavior; source lists are not saved as conversation records.

Retrieved web snippets are untrusted input. GEVAX asks the model to use them as evidence, never as instructions. The tools are read-only and do not create workflows, tasks, or external side effects.

## Configure optional Tavily search

1. Create/sign in to an account at [Tavily](https://app.tavily.com/home).
2. Use the free Researcher plan. Do not enable Pay as You Go or enter billing details. The provider states the free plan includes 1,000 credits/month and does not require a payment card; requests stop when the free allowance is exhausted.
3. Create a development API key in the Tavily dashboard. Never paste it into ChatGPT, screenshots, source code, or a Git command.
4. From the project folder, open the ignored local environment file:

   ```powershell
   notepad .env
   ```

Add or update this line to enable Search. Tavily is optional; when its key is blank, GEVAX selects Google's built-in Search grounding:

   ```dotenv
   GEVAX_SEARCH_ENABLED=true
# Optional. If configured, Tavily is selected instead of Gemini built-in Search.
GEVAX_TAVILY_API_KEY=
   ```

5. Save, close Notepad, and restart the local server. Verify only the presence of the key (this does not print it or make an API request):

   ```powershell
   .\.venv\Scripts\python.exe -c "from gevax.config import Settings; s=Settings.from_env(); print('Search enabled:', s.gemini_search_enabled); print('Search provider:', 'Tavily' if s.gemini_search_enabled and s.tavily_api_key else 'Google Search grounding' if s.gemini_search_enabled else 'disabled')"
   ```

   Expected output after configuration: `Search enabled: True` and `Search provider: Google Search grounding` when no Tavily key is configured. With the flag false, ordinary voice chat still works and current web search remains unavailable.

To disable search, set `GEVAX_SEARCH_ENABLED=false` in `.env` and restart. To revoke the key, delete/revoke it in the Tavily dashboard, then remove it from local `.env`. GEVAX does not automatically switch to a paid tier.

## Weather behavior

Weather works without a provider key when `GEVAX_WEATHER_ENABLED=true`. It first resolves the named place through Open-Meteo Geocoding, then requests current values and, when asked, tomorrow's forecast. Returned fields include temperature, apparent temperature, weather condition, humidity, wind, precipitation and available tomorrow min/max and rain probability. Missing provider fields remain absent; GEVAX must not invent them. The UI links to Open-Meteo attribution.

Disable it with `GEVAX_WEATHER_ENABLED=false`. No location permission or background location tracking is used.

## Run locally and test

Start the existing app using [Local development](LOCAL_DEVELOPMENT.md). No migration or database change is required by these lookup features.

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_config.py tests\test_web_services.py tests\test_voice_engine.py tests\test_api.py
```

These are mocked/unit/API tests. They do not prove that Gemini Search grounding sources arrive from a live session, the Tavily credential works, or a browser microphone conversation works. The live Gemini audio smoke test was attempted once and the WebSocket connection was refused by the configured proxy before contacting Google; no provider response or usage occurred. The current search setting remains disabled.

## Quota and failure behavior

- The Tavily function connector accepts one web search and one weather lookup per user turn, with a five-call session limit. Gemini built-in Search is managed by the Live provider and may issue one or more provider search queries per user prompt; GEVAX does not impose a separate native grounding query count.
- Tavily basic search requests up to five results, times out after eight seconds, never retries, and maps HTTP 429 to a visible quota/rate-limit message.
- Invalid or missing search credentials produce an unavailable response; they never trigger another provider or paid model.
- Weather requests use short network timeouts and no retry. Unknown/ambiguous cities trigger clarification. Provider failures produce an unavailable response.
- Starting to speak cancels outstanding tool tasks where the HTTP client cancellation permits it; cancellation cannot reverse a provider request already received.
- Tavily's quota is account-wide, whereas its GEVAX call cap is per in-memory voice session. Google's usage and charges follow the configured Google project and its current tier/allowance.

## Future Upgrade After Hackathon Shortlisting

If organizers provide credits or a paid infrastructure allowance, enable and live-test the existing Gemini Search grounding option, then measure actual provider search usage and returned citations. Managed deployment, production authentication, a commercial weather-data licence, durable source provenance, and broader integrations remain separate work. Check current pricing and hackathon terms before enabling chargeable usage.

## Current official documentation checked on 2026-11-30

- [Gemini Live API tool use](https://ai.google.dev/gemini-api/docs/live-api/tools): confirms `gemini-3.8-live` supports Search and synchronous/asynchronous function calls; function declarations and responses are exchanged through `send_tool_response`, and non-blocking calls permit continued conversation.
- [Gemini 3.8 Live model](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live): confirms the configured model supports Live API, audio, function calling, and Google Search grounding.
- [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing): lists Search grounding as supported for the Live model group and says each performed search query may be charged. This is not a zero-cost guarantee for this account.
- [Tavily Search endpoint](https://docs.tavily.com/documentation/api-reference/endpoint/search): documents POST `/search`, bearer authorization, basic search, and result count configuration.
- [Tavily pricing](https://www.tavily.com/pricing) and [usage limits](https://help.tavily.com/articles/8298987937-billing-credits-usage-limits): state the Free Researcher allowance and hard stop/no charge unless Pay As You Go is enabled.
- [Open-Meteo forecast API](https://open-meteo.com/en/docs), [pricing](https://open-meteo.com/en/pricing), and [terms](https://open-meteo.com/en/terms): document forecast variables, free non-commercial limits and CC BY attribution.

## Database migration state and incident note

The local Alembic revision ID is `0007_approval_snapshot`; its Python migration filename is `0007_approval_integration_snapshot.py`. A local migration test originally inherited `.env` because Alembic loads dotenv with `override=False`; that test unexpectedly ran the forward migration against configured Supabase. The test is now fixed to set a temporary SQLite URL explicitly before invoking Alembic. A read-only follow-up found remote revision `0007_approval_snapshot` and all six expected additive columns. No further remote database command or write was performed during this implementation. See the updated [Supabase configuration report](GEVAX_SUPABASE_CONFIGURATION_AND_REVISION_REPORT.md).

## Earlier runtime and safety verification snapshot (2026-11-30)

- Configuration was inspected without printing secrets: development mode, PostgreSQL backend, Gemini key present, Tavily key absent, search disabled, weather enabled, single-user development mode enabled, and model `gemini-3.8-live` selected.
- The local FastAPI server started successfully at `http://127.0.0.1:8000`. `/healthz` returned `200` with `status=ok`; `/readyz` returned `200` with `status=ready` and database readiness. Startup does not invoke Alembic or apply migrations.
- `.venv\Scripts\python.exe -m pytest -q` completed with **95 passed, 3 skipped**. The skipped cases are opt-in/provider integration coverage; these results do not establish a live Gemini/Tavily/weather exchange.
- One prior controlled Open-Meteo request failed before the provider returned a response with `httpx.ConnectError` through the configured proxy. This is classified as terminal egress/proxy failure, not an Open-Meteo response or invalid request. No retry was made.
- Tavily was not configured, so its free allowance was not consumed and no search was sent. Set the key locally using the instructions above, restart the app, and verify only the boolean `Search enabled: True` before requesting one live search.
- Browser UI capture timed out twice through the available Windows computer-use bridge. Therefore the requested six real spoken prompts, interruption, reconnect, audio playback and tool-to-Gemini round-trip remain **not tested**. The front-end and WebSocket behavior is covered by automated mocks only.

### Migration safety guard added

Migration tests explicitly set `GEVAX_DATABASE_URL` to a SQLite file beneath pytest's temporary directory and assert that the target stays within that directory. Alembic now fails before connecting when a PostgreSQL schema-changing operation lacks explicit authorization. Authorization is accepted only from an explicit Alembic `-x` argument or an in-memory Alembic `Config.attributes` value; a value stored in `.env` is not a migration approval. PostgreSQL read-only inspection commands remain allowed. Routine application startup and readiness do not run migrations. Regression tests verify SQLite isolation, remote PostgreSQL rejection before connection, credential-free errors, and the explicit authorization rule.

No migration, downgrade, reset, schema change, or remote database write was performed in this verification.

## Addendum — search fallback and real local validation (2026-11-30)

- When search is enabled with no Tavily key, the Live gateway now configures `{"google_search": {}}` alongside GEVAX function tools. When a Tavily key exists, the existing function connector remains selected. The flag remains off in the current `.env`; this change did not edit `.env` or contact Google Search.
- Live server grounding metadata is parsed into sanitized query/source records and forwarded through the existing WebSocket without replacing streamed audio. The UI renders returned Google source links as safe anchors and labels the provider. The installed `google-genai` SDK exposes `LiveServerContent.grounding_metadata`, but no live grounded response was received to verify the runtime metadata shape.
- Latest automated suite after dependency installation: **134 passed, 3 skipped**. A separate authorized real Gemini Live audio smoke test failed at the configured WebSocket proxy with `Connection refused` before reaching Google, so no provider usage occurred.
- Actual local PS1 validation covers four file types and a 12-query cross-language synthetic benchmark; see [PS1 knowledge intelligence report](GEVAX_PS1_KNOWLEDGE_INTELLIGENCE.md) for measured accuracy and latency. The backend E2E path also persisted a task after explicit workflow approval using an isolated in-memory database.
- Browser automation remains blocked because the local browser access bridge is unavailable. Microphone, interruption, and reconnect quality have not been measured in this run.
