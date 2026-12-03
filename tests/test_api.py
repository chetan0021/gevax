def workflow_payload(**overrides):
    data = {
        "schema_version": "v1",
        "name": "Create follow-up task",
        "description": "A simple executable flow",
        "nodes": [
            {
                "key": "create_task",
                "kind": "workspace.task.create",
                "config": {"title": "Call customer", "description": "Confirm delivery"},
            }
        ],
        "connections": [],
    }
    data.update(overrides)
    return data


def test_health_and_database_readiness(client):
    from sqlalchemy import text

    assert client.get("/healthz").status_code == 200
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"
    with client.app.state.SessionLocal() as session:
        assert session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1


def test_tool_catalog_exposes_capability_and_integration_keys(client):
    response = client.get("/v1/tools", headers=client.member_headers)
    assert response.status_code == 200
    tools = {item["tool_key"]: item for item in response.json()}
    assert tools["workspace.task.create"]["integration_key"] == "workspace.task.create"
    assert tools["slack.message.send"]["integration_key"] == "slack.webhook"
    assert tools["slack.message.send"]["input_schema"]["required"] == ["text"]


def test_voice_demo_page_is_served_without_login(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Start speaking" in response.text
    assert "Describe a workflow" in response.text
    assert "Use latest voice conversation" in response.text
    assert "Open visual editor" in response.text
    assert "Workspace tasks" in response.text
    assert 'id="tasks-list"' in response.text
    assert 'aria-label="Visual workflow editor"' in response.text
    assert 'id="integration-search"' in response.text
    assert 'id="integration-category"' in response.text
    assert "Save new version" in response.text
    assert "Approve selected version" in response.text


def test_live_socket_reports_missing_gemini_key_without_provider_call(client):
    created = client.post(
        "/v1/voice-sessions",
        headers=client.member_headers,
        json={"schema_version": "v1", "locale": "en"},
    )
    assert created.status_code == 201
    with client.websocket_connect(
        f"/v1/voice-sessions/{created.json()['id']}/live",
        headers=client.member_headers,
    ) as websocket:
        error = websocket.receive_json()
        assert error["code"] == "gemini_not_configured"
        assert "GEVAX_GEMINI_API_KEY" in error["message"]


def test_mocked_live_socket_streams_audio_transcripts_interrupt_and_saves_history(
    client, monkeypatch
):
    import asyncio
    from contextlib import asynccontextmanager

    from gevax.config import Settings
    from gevax.voice_engine import LiveEvent

    class FakeLiveConnection:
        def __init__(self):
            self.events = asyncio.Queue()
            self.audio = []

        async def send_audio(self, pcm):
            self.audio.append(pcm)
            await self.events.put(
                LiveEvent(
                    audio_chunks=(b"\x00\x00" * 32,),
                    input_transcript="hello GEVAX",
                    input_final=False,
                    output_transcript="Hello. How can I help?",
                    output_final=False,
                    interrupted=True,
                    turn_complete=True,
                    resumption_handle="fake-resume-handle",
                )
            )

        async def finish_audio_segment(self):
            return None

        async def send_history(self, turns):
            self.history = turns

        async def receive(self):
            while True:
                yield await self.events.get()

    class FakeGateway:
        def __init__(self):
            self.connection = FakeLiveConnection()

        @asynccontextmanager
        async def connect(self, resumption_handle=None):
            self.resumption_handle = resumption_handle
            yield self.connection

    gateway = FakeGateway()
    client.app.state.settings = Settings(
        environment="development",
        database_url="sqlite://",
        auth_secret="test-secret-that-is-long-enough",
        gemini_api_key="mock-only",
        single_user_mode=True,
        demo_user_email="owner@test.local",
        demo_workspace_name="Test workspace",
    )
    monkeypatch.setattr(client.app.state, "voice_gateway_factory", lambda _settings: gateway)
    created = client.post(
        "/v1/voice-sessions",
        json={"schema_version": "v1", "locale": "en"},
    )
    voice_id = created.json()["id"]

    with client.websocket_connect(
        f"/v1/voice-sessions/{voice_id}/live"
    ) as websocket:
        assert websocket.receive_json()["status"] == "active"
        websocket.send_bytes(b"\x01\x00" * 320)
        assert websocket.receive_json()["text"] == "hello GEVAX"
        assert websocket.receive_json()["text"] == "Hello. How can I help?"
        assert websocket.receive_bytes() == b"\x00\x00" * 32
        assert websocket.receive_json()["type"] == "interrupted"
        assert websocket.receive_json()["type"] == "turn_complete"
        websocket.send_json({"type": "stop"})

    assert gateway.connection.audio == [b"\x01\x00" * 320]
    from sqlalchemy import select

    from gevax.models import ConversationMessage, VoiceSession

    with client.app.state.SessionLocal() as session:
        voice = session.get(VoiceSession, voice_id)
        assert voice.status == "ended"
        assert voice.session_resumption_handle == "fake-resume-handle"
        messages = list(
            session.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.voice_session_id == voice_id)
                .order_by(ConversationMessage.sequence)
            )
        )
        assert [(message.role, message.text) for message in messages] == [
            ("user", "hello GEVAX"),
            ("assistant", "Hello. How can I help?"),
        ]


def test_mocked_live_search_tool_returns_sources_and_function_result(client, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager

    from gevax import web_services
    from gevax.config import Settings
    from gevax.voice_engine import LiveEvent

    calls = []

    async def fake_search(query, key):
        calls.append((query, key))
        return {"query": query, "used": True, "sources": [{
            "title": "Example source", "url": "https://example.com/current", "snippet": "Evidence"
        }]}

    monkeypatch.setattr(web_services, "web_search", fake_search)

    class FakeLive:
        async def receive(self):
            yield LiveEvent(function_calls=(
                {"id": "search-call-1", "name": "web_search", "args": {"query": "current AI news"}},
                {"id": "search-call-2", "name": "web_search", "args": {"query": "repeat search"}},
            ))
            await asyncio.Future()

        async def send_history(self, turns):
            pass

        async def send_function_response(self, function_id, name, response):
            if not hasattr(self, "function_responses"):
                self.function_responses = []
            self.function_responses.append((function_id, name, response))

    live = FakeLive()

    class Gateway:
        @asynccontextmanager
        async def connect(self, resumption_handle=None):
            yield live

    client.app.state.settings = Settings(
        environment="test", database_url="sqlite://", auth_secret="test-secret-that-is-long-enough",
        gemini_api_key="mock-only", gemini_search_enabled=True, tavily_api_key="mock-key",
        weather_enabled=True,
    )
    monkeypatch.setattr(client.app.state, "voice_gateway_factory", lambda _settings: Gateway(), raising=False)
    created = client.post("/v1/voice-sessions", headers=client.member_headers,
                          json={"schema_version": "v1", "locale": "en"})
    with client.websocket_connect(
        f"/v1/voice-sessions/{created.json()['id']}/live", headers=client.member_headers
    ) as websocket:
        session_event = websocket.receive_json()
        assert session_event["search_enabled"] is True
        assert session_event["weather_enabled"] is True
        statuses = []
        source_event = None
        while source_event is None or "unavailable" not in statuses:
            event = websocket.receive_json()
            if event["type"] == "lookup_status":
                statuses.append(event["status"])
            if event["type"] == "web_sources":
                source_event = event
        assert source_event["sources"][0]["url"] == "https://example.com/current"
        websocket.send_json({"type": "stop"})

    assert calls == [("current AI news", "mock-key")]
    assert len(live.function_responses) == 2
    assert [item[0] for item in live.function_responses] == ["search-call-1", "search-call-2"]
    assert live.function_responses[0][2]["sources"][0]["title"] == "Example source"
    assert "Only one lookup" in live.function_responses[1][2]["error"]
    assert "searching" in statuses


def test_rejected_live_resume_falls_back_to_persisted_text_context():
    import asyncio
    from contextlib import asynccontextmanager

    from gevax.voice_api import _connect_live

    class RecoveredConnection:
        async def send_history(self, turns):
            self.history = turns

    class Gateway:
        def __init__(self):
            self.connections = []

        @asynccontextmanager
        async def connect(self, resumption_handle=None):
            if resumption_handle:
                raise RuntimeError("expired provider resume handle")
            connection = RecoveredConnection()
            self.connections.append(connection)
            yield connection

    gateway = Gateway()
    history = [{"role": "user", "text": "Earlier request"}]

    async def reconnect():
        async with _connect_live(gateway, "expired-handle", history) as live:
            assert live.history == history

    asyncio.run(reconnect())
    assert len(gateway.connections) == 1


def test_auth_required_and_schema_rejects_unknown_fields(client):
    assert client.get("/v1/workflows").status_code == 401
    bad = client.post(
        "/v1/workflows",
        headers=client.member_headers,
        json={**workflow_payload(), "surprise": True},
    )
    assert bad.status_code == 422


def test_single_user_development_mode_is_loopback_only(client):
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from gevax.config import Settings
    from gevax.models import Agent, User, Workspace

    client.app.state.settings = Settings(
        environment="development",
        auth_secret="test-secret-that-is-long-enough",
        single_user_mode=True,
        demo_user_email="owner@test.local",
        demo_workspace_name="Test workspace",
    )
    local = client.get("/v1/workflows")
    assert local.status_code == 200
    assert local.json() == []

    created = client.post(
        "/v1/agents",
        json={"schema_version": "v1", "name": "Local agent", "instructions": ""},
    )
    assert created.status_code == 201
    with client.app.state.SessionLocal() as session:
        local_agent = session.scalar(select(Agent).where(Agent.id == created.json()["id"]))
        assert local_agent.workspace_id == session.scalar(
            select(User.workspace_id).where(User.email == "owner@test.local")
        )

        duplicate_workspace = Workspace(name="Test workspace")
        session.add(duplicate_workspace)
        session.flush()
        session.add(
            User(
                workspace_id=duplicate_workspace.id,
                email="owner@test.local",
                password_hash="unused-in-single-user-test",
                role="owner",
            )
        )
        session.commit()
    ambiguous = client.get("/v1/workflows")
    assert ambiguous.status_code == 503
    assert "ambiguous" in ambiguous.json()["detail"]

    remote = TestClient(client.app, client=("192.0.2.10", 50000))
    try:
        denied = remote.get("/v1/workflows")
        assert denied.status_code == 403
    finally:
        remote.close()


def test_demo_session_cookie_allows_hosted_demo_clients(client):
    from fastapi.testclient import TestClient

    from gevax.config import Settings

    client.app.state.settings = Settings(
        environment="development",
        auth_secret="test-secret-that-is-long-enough",
        single_user_mode=True,
        demo_user_email="owner@test.local",
        demo_workspace_name="Test workspace",
    )
    assert client.get("/v1/workflows").status_code == 200

    remote = TestClient(client.app, client=("192.0.2.10", 50000))
    try:
        assert remote.get("/v1/workflows").status_code == 403
        login = remote.post("/v1/auth/demo-session")
        assert login.status_code == 200
        assert "gevax_session" in remote.cookies
        allowed = remote.get("/v1/workflows")
        assert allowed.status_code == 200
    finally:
        remote.close()


def test_agent_instructions_and_config_are_persisted(client):
    created = client.post(
        "/v1/agents",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "name": "Support helper",
            "instructions": "Be concise",
            "config": {"temperature": 0.2, "locale": "en"},
        },
    )
    assert created.status_code == 201
    assert created.json()["config"] == {"temperature": 0.2, "locale": "en"}
    listed = client.get("/v1/agents", headers=client.member_headers)
    assert listed.status_code == 200
    assert listed.json()[0]["instructions"] == "Be concise"
    assert listed.json()[0]["config"]["temperature"] == 0.2


def test_create_validate_approve_execute_and_record_task(client):
    payload = workflow_payload()
    validation = client.post("/v1/workflows/validate", headers=client.member_headers, json=payload)
    assert validation.status_code == 200
    assert validation.json()["valid"] is True
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    versions = client.get(
        f"/v1/workflows/{workflow_id}/versions", headers=client.member_headers
    )
    assert versions.status_code == 200
    assert len(versions.json()) == 1
    assert versions.json()[0]["revision"] == 1
    requested = client.post(
        f"/v1/workflows/{workflow_id}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1", "comment": "Please review"},
    )
    assert requested.status_code == 201
    approval_id = requested.json()["id"]
    assert requested.json()["status"] == "pending"
    # A different workspace admin must make the decision.
    approved = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers=client.member_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert approved.status_code == 403
    approved = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve", "comment": "Reviewed"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    executed = client.post(
        f"/v1/workflows/{workflow_id}/executions?approval_id={approval_id}",
        headers=client.member_headers,
    )
    assert executed.status_code == 201
    assert executed.json()["status"] == "succeeded"
    from gevax.models import ApprovalRequest, Execution

    with client.app.state.SessionLocal() as session:
        approval_row = session.get(ApprovalRequest, approval_id)
        execution_row = session.get(Execution, executed.json()["id"])
        assert approval_row.workflow_version_id == execution_row.workflow_version_id
    task_id = executed.json()["steps"][0]["output"]["task_id"]
    tasks = client.get("/v1/tasks", headers=client.member_headers)
    assert tasks.status_code == 200
    assert any(task["id"] == task_id and task["title"] == "Call customer" for task in tasks.json())
    duplicate = client.post(
        f"/v1/workflows/{workflow_id}/executions?approval_id={approval_id}",
        headers=client.member_headers,
    )
    assert duplicate.status_code == 409


def test_execution_claim_and_step_are_committed_before_capability_dispatch(client, monkeypatch):
    from sqlalchemy import select

    from gevax.models import Execution, ExecutionStep
    from gevax.services import dispatch_capability as real_dispatch

    created = client.post("/v1/workflows", headers=client.member_headers, json=workflow_payload())
    workflow_id = created.json()["id"]
    approval = client.post(
        f"/v1/workflows/{workflow_id}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    approval_id = approval.json()["id"]
    decided = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert decided.status_code == 200
    seen = []

    def observe_before_dispatch(key, payload, context, version=None):
        with client.app.state.SessionLocal() as observer:
            execution = observer.get(Execution, context.execution_id)
            step = observer.scalar(
                select(ExecutionStep).where(ExecutionStep.execution_id == context.execution_id)
            )
            seen.append((execution.status, step.status, step.node_key))
        return real_dispatch(key, payload, context, version)

    monkeypatch.setattr("gevax.services.dispatch_capability", observe_before_dispatch)
    result = client.post(
        f"/v1/workflows/{workflow_id}/executions?approval_id={approval_id}",
        headers=client.member_headers,
    )
    assert result.status_code == 201, result.text
    assert result.json()["status"] == "succeeded"
    assert seen == [("running", "running", "create_task")]


def test_tenant_isolation_and_bad_graph(client):
    created = client.post("/v1/workflows", headers=client.member_headers, json=workflow_payload())
    workflow_id = created.json()["id"]
    hidden = client.get(f"/v1/workflows/{workflow_id}", headers=client.other_headers)
    assert hidden.status_code == 404
    cyclic = workflow_payload(
        nodes=[
            {"key": "one", "kind": "workspace.task.create", "config": {"title": "1"}},
            {"key": "two", "kind": "workspace.task.create", "config": {"title": "2"}},
        ],
        connections=[{"source": "one", "target": "two"}, {"source": "two", "target": "one"}],
    )
    result = client.post("/v1/workflows/validate", headers=client.member_headers, json=cyclic)
    assert result.status_code == 200
    assert result.json()["valid"] is False
    assert any(issue["code"] == "workflow_cycle" for issue in result.json()["issues"])


def test_invalid_workflow_cannot_be_approved(client):
    payload = workflow_payload(
        nodes=[{"key": "shell", "kind": "system.shell", "config": {"title": "do not execute"}}]
    )
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    assert created.status_code == 201
    response = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "workflow_invalid"


def test_workflow_edit_requires_current_revision(client):
    created = client.post("/v1/workflows", headers=client.member_headers, json=workflow_payload())
    workflow_id = created.json()["id"]
    before = client.get(
        f"/v1/workflows/{workflow_id}/versions", headers=client.member_headers
    )
    assert [version["revision"] for version in before.json()] == [1]
    update = {
        "schema_version": "v1",
        "expected_revision": 1,
        "name": "Edited name",
        "description": "Edited",
        "change_note": "Renamed task and updated description",
        "nodes": [
            {
                "key": "create_task",
                "kind": "workspace.task.create",
                "config": {"title": "Updated task"},
            }
        ],
        "connections": [],
    }
    edited = client.patch(
        f"/v1/workflows/{workflow_id}", headers=client.member_headers, json=update
    )
    assert edited.status_code == 200
    assert edited.json()["revision"] == 2
    after = client.get(
        f"/v1/workflows/{workflow_id}/versions", headers=client.member_headers
    )
    assert [version["revision"] for version in after.json()] == [2, 1]
    assert after.json()[0]["definition"]["name"] == "Edited name"
    assert after.json()[0]["changes"]["change_note"] == "Renamed task and updated description"
    assert after.json()[0]["changes"]["nodes_changed"] == ["create_task"]
    assert after.json()[1]["definition"]["name"] == "Create follow-up task"
    stale = client.patch(f"/v1/workflows/{workflow_id}", headers=client.member_headers, json=update)
    assert stale.status_code == 409


def test_editing_after_approval_invalidates_the_exact_approved_version(client):
    created = client.post("/v1/workflows", headers=client.member_headers, json=workflow_payload())
    workflow_id = created.json()["id"]
    request = client.post(
        f"/v1/workflows/{workflow_id}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    approval_id = request.json()["id"]
    approved = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert approved.json()["workflow_version_id"] == request.json()["workflow_version_id"]

    changed = workflow_payload(name="Changed after review")
    changed["expected_revision"] = 1
    edited = client.patch(
        f"/v1/workflows/{workflow_id}", headers=client.member_headers, json=changed
    )
    assert edited.status_code == 200
    approvals = client.get("/v1/approvals", headers=client.owner_headers)
    assert next(item for item in approvals.json() if item["id"] == approval_id)["status"] == "invalidated"
    execution = client.post(
        f"/v1/workflows/{workflow_id}/executions?approval_id={approval_id}",
        headers=client.member_headers,
    )
    assert execution.status_code == 403


def test_single_user_development_can_explicitly_approve_and_execute(client):
    from gevax.config import Settings

    client.app.state.settings = Settings(
        environment="development",
        auth_secret="test-secret-that-is-long-enough",
        single_user_mode=True,
        demo_user_email="owner@test.local",
        demo_workspace_name="Test workspace",
    )
    created = client.post("/v1/workflows", headers=client.owner_headers, json=workflow_payload())
    approval = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.owner_headers,
        json={"schema_version": "v1"},
    )
    approved = client.post(
        f"/v1/approvals/{approval.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"


def test_conditional_execution_records_the_selected_and_skipped_branch(client):
    payload = workflow_payload(
        inputs=[
            {"name": "priority", "data_type": "string", "required": True, "value": "urgent"}
        ],
        nodes=[
            {"key": "check_priority", "kind": "workflow.condition", "config": {"input": "priority", "operator": "equals", "value": "urgent"}},
            {"key": "urgent_task", "kind": "workspace.task.create", "config": {"title": "Urgent task"}},
            {"key": "normal_task", "kind": "workspace.task.create", "config": {"title": "Normal task"}},
        ],
        connections=[
            {"source": "check_priority", "target": "urgent_task", "when": "true"},
            {"source": "check_priority", "target": "normal_task", "when": "false"},
        ],
    )
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    assert created.status_code == 201
    approval = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 201
    client.post(
        f"/v1/approvals/{approval.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    run = client.post(
        f"/v1/workflows/{created.json()['id']}/executions?approval_id={approval.json()['id']}",
        headers=client.member_headers,
    )
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "succeeded"
    assert [step["status"] for step in run.json()["steps"]] == ["succeeded", "succeeded", "skipped"]
    history = client.get(
        f"/v1/workflows/{created.json()['id']}/executions", headers=client.member_headers
    )
    assert history.status_code == 200
    assert history.json()[0]["workflow_version_id"] == approval.json()["workflow_version_id"]


def test_condition_graph_requires_true_and_false_edges(client):
    payload = workflow_payload(
        inputs=[{"name": "enabled", "data_type": "boolean", "value": True}],
        nodes=[
            {"key": "check", "kind": "workflow.condition", "config": {"input": "enabled", "operator": "equals", "value": True}},
            {"key": "task", "kind": "workspace.task.create", "config": {"title": "Do it"}},
        ],
        connections=[{"source": "check", "target": "task", "when": "true"}],
    )
    result = client.post("/v1/workflows/validate", headers=client.member_headers, json=payload)
    assert result.status_code == 200
    assert any(issue["code"] == "condition_branches_incomplete" for issue in result.json()["issues"])


def test_missing_integration_blocks_approval_and_execution(client):
    payload = workflow_payload(required_integrations=["google.gmail.send"])
    validation = client.post("/v1/workflows/validate", headers=client.member_headers, json=payload)
    assert validation.status_code == 200
    assert any(issue["code"] == "integration_unavailable" for issue in validation.json()["issues"])
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    approval = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 422


def test_version_records_validation_report(client):
    created = client.post("/v1/workflows", headers=client.member_headers, json=workflow_payload())
    versions = client.get(
        f"/v1/workflows/{created.json()['id']}/versions", headers=client.member_headers
    )
    assert versions.status_code == 200
    assert versions.json()[0]["validation"]["valid"] is True
    assert versions.json()[0]["validation"]["execution_order"] == ["create_task"]


def test_requester_cannot_approve_own_workflow(client):
    created = client.post("/v1/workflows", headers=client.owner_headers, json=workflow_payload())
    request = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.owner_headers,
        json={"schema_version": "v1"},
    )
    decision = client.post(
        f"/v1/approvals/{request.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert decision.status_code == 403
    assert decision.json()["error"]["code"] == "separation_of_duties"


def test_execution_failure_is_logged_and_remaining_steps_are_skipped(client, monkeypatch):
    payload = workflow_payload(
        nodes=[
            {"key": "first", "kind": "workspace.task.create", "config": {"title": "First"}},
            {"key": "second", "kind": "workspace.task.create", "config": {"title": "Second"}},
        ],
        connections=[{"source": "first", "target": "second"}],
    )
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    workflow_id = created.json()["id"]
    request = client.post(
        f"/v1/workflows/{workflow_id}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    approval_id = request.json()["id"]
    approved = client.post(
        f"/v1/approvals/{approval_id}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert approved.status_code == 200

    def fail_tool(**_kwargs):
        raise ValueError("provider details should not be exposed")

    monkeypatch.setattr("gevax.integration_framework.WorkspaceTask", fail_tool)
    result = client.post(
        f"/v1/workflows/{workflow_id}/executions?approval_id={approval_id}",
        headers=client.member_headers,
    )
    assert result.status_code == 201
    assert result.json()["status"] == "failed"
    assert [step["status"] for step in result.json()["steps"]] == ["failed", "skipped"]
    assert "provider details" not in result.text


def test_malformed_json_and_unavailable_database(client):
    malformed = client.post(
        "/v1/workflows",
        headers={**client.member_headers, "Content-Type": "application/json"},
        content="{",
    )
    assert malformed.status_code == 422

    class BrokenSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, *_args):
            raise RuntimeError("private database details")

    client.app.state.SessionLocal = BrokenSession
    unavailable = client.get("/readyz")
    assert unavailable.status_code == 500
    assert "private database details" not in unavailable.text


def test_transcript_persistence_is_explicit_owner_scoped_and_stops_when_ended(client):
    created = client.post(
        "/v1/voice-sessions",
        headers=client.member_headers,
        json={"schema_version": "v1", "locale": "en"},
    )
    voice_id = created.json()["id"]
    message = {"schema_version": "v1", "role": "user", "text": "Create a task", "metadata": {}}
    persisted = client.post(
        f"/v1/voice-sessions/{voice_id}/messages", headers=client.member_headers, json=message
    )
    assert persisted.status_code == 201
    hidden = client.post(
        f"/v1/voice-sessions/{voice_id}/messages", headers=client.owner_headers, json=message
    )
    assert hidden.status_code == 404
    ended = client.post(f"/v1/voice-sessions/{voice_id}/end", headers=client.member_headers)
    assert ended.status_code == 200
    rejected = client.post(
        f"/v1/voice-sessions/{voice_id}/messages", headers=client.member_headers, json=message
    )
    assert rejected.status_code == 409


def test_openapi_has_versioned_workflow_and_execution_contracts(client):
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    schemas = spec.json()["components"]["schemas"]
    assert "WorkflowCreate" in schemas
    assert "ExecutionOut" in schemas
    assert "/v1/workflows/{workflow_id}/executions" in spec.json()["paths"]


def test_dev_auth_uses_password_and_is_disabled_outside_development(client):
    from gevax.config import Settings

    client.app.state.settings = Settings(
        environment="development", auth_secret="test-secret-that-is-long-enough"
    )
    good = client.post(
        "/v1/auth/dev-token",
        json={
            "schema_version": "v1",
            "email": "member@test.local",
            "password": "member-password-123",
        },
    )
    assert good.status_code == 200
    bad = client.post(
        "/v1/auth/dev-token",
        json={
            "schema_version": "v1",
            "email": "member@test.local",
            "password": "incorrect-password",
        },
    )
    assert bad.status_code == 401
    client.app.state.settings = Settings(
        environment="production",
        auth_secret="test-secret-long-enough-for-production-1234",
        database_url="postgresql+psycopg://test:password@localhost:5432/gevax",
    )
    disabled = client.post(
        "/v1/auth/dev-token",
        json={
            "schema_version": "v1",
            "email": "member@test.local",
            "password": "member-password-123",
        },
    )
    assert disabled.status_code == 404


def test_workflow_creation_rejects_dangling_connection(client):
    payload = workflow_payload(connections=[{"source": "create_task", "target": "missing"}])
    response = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "dangling_connection"
