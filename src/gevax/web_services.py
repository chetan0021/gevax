"""Capped, backend-only public web search and weather lookups for voice turns."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx


class LookupError(Exception):
    """A lookup failed or was unavailable; callers must not invent a result."""


def _safe_source_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    return value


async def web_search(query: str, api_key: str) -> dict:
    if not isinstance(query, str):
        raise LookupError("Search query must be text.")
    query = " ".join(query.split())
    if not query or len(query) > 500:
        raise LookupError("Search query must contain 1 to 500 characters.")
    if not api_key.strip():
        raise LookupError("Live web search is not configured.")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0)) as client:
            response = await client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {api_key.strip()}"},
                json={
                    "query": query,
                    "topic": "general",
                    "search_depth": "basic",
                    "max_results": 5,
                    "include_answer": False,
                    "include_raw_content": False,
                },
            )
    except httpx.TimeoutException as exc:
        raise LookupError("Search timed out. Please try again later.") from exc
    except httpx.HTTPError as exc:
        raise LookupError("Search is temporarily unavailable.") from exc
    if response.status_code == 429:
        raise LookupError("The free search quota or rate limit is temporarily exhausted.")
    if response.status_code in {401, 403}:
        raise LookupError("The configured search credential was rejected.")
    if response.is_error:
        raise LookupError("Search is temporarily unavailable.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise LookupError("Search returned an unreadable response.") from exc
    results = payload.get("results") if isinstance(payload, dict) else None
    sources: list[dict[str, str]] = []
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        url = _safe_source_url(item.get("url"))
        title = item.get("title")
        content = item.get("content")
        if not url or not isinstance(title, str) or not isinstance(content, str):
            continue
        sources.append({"title": title[:240], "url": url, "snippet": content[:1200]})
        if len(sources) == 5:
            break
    return {"query": query, "sources": sources, "used": True}


_WMO = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "depositing rime fog", 51: "light drizzle", 53: "moderate drizzle",
    55: "dense drizzle", 56: "light freezing drizzle", 57: "dense freezing drizzle",
    61: "slight rain", 63: "moderate rain", 65: "heavy rain", 66: "light freezing rain",
    67: "heavy freezing rain", 71: "slight snow", 73: "moderate snow", 75: "heavy snow",
    77: "snow grains", 80: "slight rain showers", 81: "moderate rain showers",
    82: "violent rain showers", 85: "slight snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with slight hail", 99: "thunderstorm with heavy hail",
}


async def get_weather(location: str, forecast: bool = False) -> dict:
    """Look up a named place and current/next-day values from Open-Meteo."""
    if not isinstance(location, str) or (forecast is not None and type(forecast) is not bool):
        raise LookupError("Weather lookup needs a text location and a true/false forecast flag.")
    location = " ".join(location.split())
    if not location:
        raise LookupError("Ask the user which city or place they mean.")
    if len(location) > 120:
        raise LookupError("The location name is too long.")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0)) as client:
            geo_response = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": location, "count": 5, "language": "en", "format": "json"},
            )
            geo_response.raise_for_status()
            geo_data = geo_response.json()
            places = geo_data.get("results", []) if isinstance(geo_data, dict) else []
            if not places:
                raise LookupError("No matching place was found. Ask the user to clarify the city.")
            exact = [p for p in places if str(p.get("name", "")).casefold() == location.casefold()]
            candidates = exact or places
            if len(candidates) > 1:
                labels = [", ".join(str(x) for x in (p.get("name"), p.get("admin1"), p.get("country_code")) if x) for p in candidates[:4]]
                raise LookupError("That place name is ambiguous. Ask which one: " + "; ".join(labels))
            place = candidates[0]
            params = {
                "latitude": place["latitude"], "longitude": place["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 2 if forecast else 1,
                "timezone": "auto",
                "temperature_unit": "celsius",
                "wind_speed_unit": "kmh",
                "precipitation_unit": "mm",
            }
            forecast_response = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
            forecast_response.raise_for_status()
            data = forecast_response.json()
    except LookupError:
        raise
    except httpx.TimeoutException as exc:
        raise LookupError("Weather lookup timed out. Please try again later.") from exc
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise LookupError("Weather data is temporarily unavailable.") from exc

    current = data.get("current", {})
    daily = data.get("daily", {})
    code = current.get("weather_code")
    result = {
        "location": ", ".join(str(x) for x in (place.get("name"), place.get("admin1"), place.get("country_code")) if x),
        "timezone": data.get("timezone"),
        "observed_at": current.get("time"),
        "temperature_c": current.get("temperature_2m"),
        "feels_like_c": current.get("apparent_temperature"),
        "condition": _WMO.get(code) if isinstance(code, int) else None,
        "humidity_percent": current.get("relative_humidity_2m"),
        "wind_speed_kmh": current.get("wind_speed_10m"),
        "precipitation_mm": current.get("precipitation"),
        "source": "Open-Meteo",
        "source_url": "https://open-meteo.com/",
    }
    if forecast:
        result["tomorrow"] = {
            "date": daily.get("time", [None, None])[1] if len(daily.get("time", [])) > 1 else None,
            "condition": _WMO.get(daily.get("weather_code", [None, None])[1]) if len(daily.get("weather_code", [])) > 1 else None,
            "temperature_min_c": daily.get("temperature_2m_min", [None, None])[1] if len(daily.get("temperature_2m_min", [])) > 1 else None,
            "temperature_max_c": daily.get("temperature_2m_max", [None, None])[1] if len(daily.get("temperature_2m_max", [])) > 1 else None,
            "precipitation_probability_percent": daily.get("precipitation_probability_max", [None, None])[1] if len(daily.get("precipitation_probability_max", [])) > 1 else None,
        }
    return result
