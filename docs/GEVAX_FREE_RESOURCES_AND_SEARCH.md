# GEVAX Free Resources, Voice Search, and Weather

**Status:** Implemented locally; provider behavior is covered by mocked tests. Tavily was not configured, so no search request was made. One attempted live Open-Meteo weather check failed with `httpx.ConnectError` because terminal outbound API access was unavailable through the configured proxy. No Gemini tool round-trip was attempted.

## Free-resource policy

GEVAX keeps its existing Python/FastAPI/SQLAlchemy/Alembic stack and uses the configured Gemini Live model. Google Search grounding is not enabled. Google’s current pricing page has different-looking statements in the general tools table and the Gemini Live model table; the general Gemini 3+ Google Search grounding row says unavailable on Free Tier, while Live lists the feature as supported and says each search query may be charged. With no billing activation allowed, GEVAX uses a separate free search provider only when explicitly configured.

| Capability | Provider | Configuration | Free-tier limits and caveats |
|---|---|---|---|
| Current public web search | Tavily Search API, basic depth | Optional backend-only key; off until enabled | Free Researcher plan: 1,000 credits/month, no card required; basic search uses one credit. No retries; GEVAX limits to one search per user turn and five per voice session. Requests stop on provider quota/rate limit. |
| Current weather and tomorrow forecast | Open-Meteo geocoding + forecast APIs | No key; enabled by default | Free endpoint is for non-commercial use only, with published daily/hourly/minute limits and CC BY attribution. No uptime guarantee. GEVAX asks for a city and clarifies ambiguous place names. |
| Speech conversation | Existing Gemini Live connection | Existing backend key/model settings | Existing Gemini model quotas still apply. This change does not increase those quotas or activate billing. |

If the project is used commercially, do not use Open-Meteo’s free endpoint; its terms require a commercial-use plan for commercial use. A hackathon prototype is treated here as non-commercial evaluation. Recheck provider terms before public or commercial use.

## What happens during voice chat

1. Gemini receives the existing microphone stream and decides whether a current-information lookup is needed.
2. The backend executes only `web_search` or `get_weather`; the API key never reaches the browser.
3. Search sources are restricted to HTTP/HTTPS URLs with a hostname and no embedded credentials. Source titles/snippets are rendered as text, not HTML.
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

   Add or update these lines, replacing the right-hand side locally in Notepad:

   ```dotenv
   GEVAX_SEARCH_ENABLED=true
   GEVAX_TAVILY_API_KEY=PASTE_YOUR_TAVILY_KEY_HERE
   ```

5. Save, close Notepad, and restart the local server. Verify only the presence of the key (this does not print it or make an API request):

   ```powershell
   .\.venv\Scripts\python.exe -c "from gevax.config import Settings; s=Settings.from_env(); print('Search enabled:', s.gemini_search_enabled and bool(s.tavily_api_key))"
   ```

   Expected output after configuration: `Search enabled: True`. Without a key or with the enable flag false, ordinary voice chat still works and the UI says current web search is unavailable.

To disable search, set `GEVAX_SEARCH_ENABLED=false` in `.env` and restart. To revoke the key, delete/revoke it in the Tavily dashboard, then remove it from local `.env`. GEVAX does not automatically switch to a paid tier.

## Weather behavior

Weather works without a provider key when `GEVAX_WEATHER_ENABLED=true`. It first resolves the named place through Open-Meteo Geocoding, then requests current values and, when asked, tomorrow's forecast. Returned fields include temperature, apparent temperature, weather condition, humidity, wind, precipitation and available tomorrow min/max and rain probability. Missing provider fields remain absent; GEVAX must not invent them. The UI links to Open-Meteo attribution.

Disable it with `GEVAX_WEATHER_ENABLED=false`. No location permission or background location tracking is used.

## Run locally and test

Start the existing app using [Local development](LOCAL_DEVELOPMENT.md). No migration or database change is required by these lookup features.

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_config.py tests\test_web_services.py tests\test_voice_engine.py tests\test_api.py
```

These are mocked/unit/API tests. They do not prove that the real Tavily credential, Gemini model quota, browser microphone, audio playback or real voice tool round-trip works. The live Open-Meteo check was attempted once but terminal egress failed at the proxy, before any provider response. Tavily was not configured, so no live search request was made. The ordinary Gemini Live integration test remains opt-in and may use provider quota.

## Quota and failure behavior

- One web search and one weather lookup may be accepted per user turn, with at most five of each per voice session.
- Search uses Tavily `basic`, requests up to five results, times out after eight seconds, never retries, and maps HTTP 429 to a visible free-quota/rate-limit message.
- Invalid or missing search credentials produce an unavailable response; they never trigger another provider or paid model.
- Weather requests use short network timeouts and no retry. Unknown/ambiguous cities trigger clarification. Provider failures produce an unavailable response.
- Starting to speak cancels outstanding tool tasks where the HTTP client cancellation permits it; cancellation cannot reverse a provider request already received.
- Tavily's provider quota is account-wide, whereas the five-call cap is per in-memory voice session. It resets when a new voice session is created; Tavily remains the monthly hard stop.

## Future Upgrade After Hackathon Shortlisting

If organizers provide credits or a paid infrastructure allowance, the team can evaluate Gemini Search grounding for returned native grounding metadata and citations, higher search quotas, managed deployment, production authentication, a commercial weather-data licence, durable source provenance, and broader integrations. None of those paid capabilities is activated by this implementation. Any future paid activation should be separately approved and rechecked against current pricing and the organizers' terms.

## Current official documentation checked on 2026-11-30

- [Gemini Live API tool use](https://ai.google.dev/gemini-api/docs/live-api/tools): confirms `gemini-3.8-live` supports Search and synchronous/asynchronous function calls; function declarations and responses are exchanged through `send_tool_response`, and non-blocking calls permit continued conversation.
- [Gemini 3.8 Live model](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-live): confirms the configured model supports Live API, audio, function calling, and Google Search grounding.
- [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing): lists Gemini 3+ Search grounding as unavailable in the general Free Tier row, while the Live-specific row says “Supported”; also states each actual search query may be charged. Because the pricing wording is not a safe no-billing guarantee, this project does not enable native Google Search grounding.
- [Tavily Search endpoint](https://docs.tavily.com/documentation/api-reference/endpoint/search): documents POST `/search`, bearer authorization, basic search, and result count configuration.
- [Tavily pricing](https://www.tavily.com/pricing) and [usage limits](https://help.tavily.com/articles/8298987937-billing-credits-usage-limits): state the Free Researcher allowance and hard stop/no charge unless Pay As You Go is enabled.
- [Open-Meteo forecast API](https://open-meteo.com/en/docs), [pricing](https://open-meteo.com/en/pricing), and [terms](https://open-meteo.com/en/terms): document forecast variables, free non-commercial limits and CC BY attribution.

## Database migration state and incident note

The local head is `0007_approval_snapshot` (shortened from the overlong identifier while preserving the migration filename). A local migration test originally inherited `.env` because Alembic loads dotenv with `override=False`; that test unexpectedly ran the forward migration against configured Supabase. The test is now fixed to set a temporary SQLite URL explicitly before invoking Alembic. A read-only follow-up found remote revision `0007_approval_snapshot` and all six expected additive columns. No further remote database command or write was performed during this implementation. See the updated [Supabase configuration report](GEVAX_SUPABASE_CONFIGURATION_AND_REVISION_REPORT.md).
