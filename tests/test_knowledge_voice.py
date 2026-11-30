from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from gevax.config import Settings
from gevax.voice_engine import LiveEvent


def test_voice_knowledge_tool_returns_workspace_passages_and_sources(client, monkeypatch):
    upload = client.post(
        "/v1/knowledge/documents/upload",
        headers={"X-File-Name": "safety.txt", **client.owner_headers},
        content=b"For a fire emergency, use the east exit and gather at the assembly point.",
    )
    assert upload.json()["status"] == "ready"

    class FakeLive:
        def __init__(self):
            self.function_responses = []

        async def receive(self):
            yield LiveEvent(function_calls=(
                {
                    "id": "knowledge-call-1",
                    "name": "search_knowledge",
                    "args": {"query": "What exit should we use in a fire?"},
                },
            ))
            await asyncio.Future()

        async def send_history(self, _turns):
            return None

        async def send_function_response(self, function_id, name, response):
            self.function_responses.append((function_id, name, response))

    live = FakeLive()

    class Gateway:
        @asynccontextmanager
        async def connect(self, resumption_handle=None):
            self.resumption_handle = resumption_handle
            yield live

    gateway = Gateway()
    client.app.state.settings = Settings(
        environment="development",
        database_url="sqlite://",
        auth_secret="test-secret-that-is-long-enough",
        gemini_api_key="mock-only",
        single_user_mode=True,
        demo_user_email="owner@test.local",
        demo_workspace_name="Test workspace",
    )
    monkeypatch.setattr(
        client.app.state, "voice_gateway_factory", lambda _settings: gateway, raising=False
    )
    created = client.post(
        "/v1/voice-sessions",
        headers=client.owner_headers,
        json={"schema_version": "v1", "locale": "en"},
    )
    voice_id = created.json()["id"]

    with client.websocket_connect(
        f"/v1/voice-sessions/{voice_id}/live", headers=client.owner_headers
    ) as websocket:
        assert websocket.receive_json()["type"] == "session"
        assert websocket.receive_json()["lookup"] == "search_knowledge"
        source_event = websocket.receive_json()
        assert source_event["type"] == "knowledge_sources"
        assert source_event["results"][0]["reference"] == "safety.txt, section 1"
        assert "east exit" in source_event["results"][0]["content"]
        websocket.send_json({"type": "stop"})

    assert live.function_responses[0][0:2] == ("knowledge-call-1", "search_knowledge")
    assert "east exit" in live.function_responses[0][2]["results"][0]["content"]
