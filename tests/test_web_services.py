import asyncio

import pytest

from gevax import web_services


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.is_error = status_code >= 400

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.is_error:
            raise web_services.httpx.HTTPStatusError("bad", request=None, response=None)


class FakeClient:
    def __init__(self, *args, **kwargs):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse({"results": [
            {"title": "Official", "url": "https://example.com/page", "content": "Current facts."},
            {"title": "Unsafe", "url": "javascript:alert(1)", "content": "bad"},
            {"title": "Creds", "url": "https://user:pass@example.com", "content": "bad"},
        ]})


def test_search_parses_and_filters_source_urls(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(web_services.httpx, "AsyncClient", lambda **kw: fake)
    result = asyncio.run(web_services.web_search("latest robotics", "server-key"))
    assert result["query"] == "latest robotics"
    assert result["used"] is True
    assert result["sources"] == [{
        "title": "Official", "url": "https://example.com/page", "snippet": "Current facts."
    }]
    url, request = fake.calls[0]
    assert url.endswith("/search")
    assert request["headers"]["Authorization"] == "Bearer server-key"
    assert request["json"]["search_depth"] == "basic"
    assert request["json"]["max_results"] == 5


def test_search_missing_key_and_quota_exhaustion_fail_closed(monkeypatch):
    with pytest.raises(web_services.LookupError, match="not configured"):
        asyncio.run(web_services.web_search("current news", ""))

    class LimitedClient(FakeClient):
        async def post(self, url, **kwargs):
            return FakeResponse({}, status_code=429)

    monkeypatch.setattr(web_services.httpx, "AsyncClient", LimitedClient)
    with pytest.raises(web_services.LookupError, match="quota"):
        asyncio.run(web_services.web_search("current news", "server-key"))


def test_weather_uses_named_city_and_returns_available_fields(monkeypatch):
    class WeatherClient(FakeClient):
        async def get(self, url, params):
            if "geocoding" in url:
                return FakeResponse({"results": [{
                    "name": "Bengaluru", "admin1": "Karnataka", "country_code": "IN",
                    "latitude": 12.97, "longitude": 77.59,
                }]})
            assert params["timezone"] == "auto"
            assert params["temperature_unit"] == "celsius"
            assert params["wind_speed_unit"] == "kmh"
            assert params["precipitation_unit"] == "mm"
            return FakeResponse({
                "timezone": "Asia/Kolkata",
                "current": {
                    "time": "2026-11-30T12:00", "temperature_2m": 26.4,
                    "relative_humidity_2m": 44, "apparent_temperature": 27,
                    "precipitation": 0, "weather_code": 1, "wind_speed_10m": 8.1,
                },
                "daily": {
                    "time": ["2026-11-30", "2026-12-01"],
                    "weather_code": [1, 2], "temperature_2m_min": [18, 19],
                    "temperature_2m_max": [27, 28], "precipitation_probability_max": [0, 10],
                },
            })

    monkeypatch.setattr(web_services.httpx, "AsyncClient", WeatherClient)
    result = asyncio.run(web_services.get_weather("Bengaluru", forecast=True))
    assert result["location"] == "Bengaluru, Karnataka, IN"
    assert result["temperature_c"] == 26.4
    assert result["condition"] == "mainly clear"
    assert result["humidity_percent"] == 44
    assert result["tomorrow"]["temperature_max_c"] == 28
    assert result["source"] == "Open-Meteo"


def test_weather_requires_city_and_clarifies_ambiguous_names(monkeypatch):
    with pytest.raises(web_services.LookupError, match="which city"):
        asyncio.run(web_services.get_weather(""))

    class AmbiguousClient(FakeClient):
        async def get(self, url, params):
            return FakeResponse({"results": [
                {"name": "Springfield", "admin1": "Illinois", "country_code": "US"},
                {"name": "Springfield", "admin1": "Oregon", "country_code": "US"},
            ]})

    monkeypatch.setattr(web_services.httpx, "AsyncClient", AmbiguousClient)
    with pytest.raises(web_services.LookupError, match="ambiguous"):
        asyncio.run(web_services.get_weather("Springfield"))
