import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from gevax.models import Execution, Workflow, WorkflowVersion
from gevax.workflow_generation import (
    GeminiWorkflowGenerator,
    WorkflowGenerationResult,
    _provider_json_schema,
)


def generated_result(*, clarify=False, title="Prepare weekly report"):
    return WorkflowGenerationResult(
        intent="Create a workspace task",
        business_objective="Record the requested work for the workspace",
        entities=[
            {"name": "task_title", "value": title, "source_quote": f"titled {title}"}
        ],
        parameters={"title": title},
        trigger={"type": "manual", "description": "Started when requested"},
        inputs=[],
        conditions=[],
        required_actions=["workspace.task.create"],
        dependencies=[],
        expected_outputs=["One workspace task"],
        failure_handling="Keep the workflow as a draft if it cannot be validated.",
        required_integrations=["workspace.task.create"],
        execution_requirements=["Review before any future execution"],
        missing_information=["Please provide the title"] if clarify else [],
        ambiguities=[],
        clarification_question="What title should I use?" if clarify else None,
        workflow=None
        if clarify
        else {
            "schema_version": "v1",
            "name": title,
            "description": "Create the requested workspace task",
            "trigger": {"type": "manual", "description": "Started by the user"},
            "inputs": [],
            "conditions": [],
            "dependencies": [],
            "expected_outputs": ["One workspace task"],
            "failure_handling": "Keep the draft unchanged if validation fails.",
            "required_integrations": ["workspace.task.create"],
            "execution_requirements": ["Human review before any later execution"],
            "nodes": [
                {
                    "key": "create_task",
                    "kind": "workspace.task.create",
                    "config": {"title": title, "description": ""},
                }
            ],
            "connections": [],
        },
    )


class FakeGenerator:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def generate(self, turns, **kwargs):
        self.calls.append((turns, kwargs))
        return self.result


def test_generator_uses_fallback_model_after_temporary_provider_error(monkeypatch):
    from google import genai

    class FakeModels:
        def __init__(self):
            self.calls = []

        def generate_content(self, *, model, **kwargs):
            self.calls.append(model)
            if model == "gemini-3.8-flash":
                raise RuntimeError("503 UNAVAILABLE")
            return SimpleNamespace(text=generated_result().model_dump_json())

    fake_models = FakeModels()
    fake_client = SimpleNamespace(models=fake_models, close=lambda: None)
    monkeypatch.setattr(genai, "Client", lambda **kwargs: fake_client)
    generator = GeminiWorkflowGenerator(
        "test-only-key", "gemini-3.8-flash", "gemini-3.6-flash"
    )

    result = generator.generate([{"role": "user", "text": "Create a task"}])

    assert result.workflow is not None
    assert fake_models.calls == ["gemini-3.8-flash", "gemini-3.6-flash"]


def test_provider_schema_omits_limits_but_local_schema_keeps_validation():
    schema_text = json.dumps(_provider_json_schema())
    assert "maxItems" not in schema_text
    assert "maxLength" not in schema_text
    assert "maxProperties" not in schema_text
    result = generated_result().model_dump()
    result["intent"] = "x" * 501
    with pytest.raises(ValueError):
        WorkflowGenerationResult.model_validate(result)


def test_generation_clarifies_without_persisting(client):
    fake = FakeGenerator(generated_result(clarify=True))
    client.app.state.workflow_generator_factory = lambda _settings: fake

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Set up the follow-up."},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "clarification_needed"
    assert response.json()["clarification_question"] == "What title should I use?"
    with client.app.state.SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(Workflow)) == 0
        assert session.scalar(select(func.count()).select_from(WorkflowVersion)) == 0
        assert session.scalar(select(func.count()).select_from(Execution)) == 0


def test_generation_saves_only_validated_draft_and_does_not_execute(client):
    fake = FakeGenerator(generated_result())
    client.app.state.workflow_generator_factory = lambda _settings: fake

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Create a task titled Prepare weekly report."},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["validation"]["valid"] is True
    assert payload["workflow"]["status"] == "draft"
    assert payload["workflow"]["trigger"]["type"] == "manual"
    assert fake.calls[0][0] == [
        {"role": "user", "text": "Create a task titled Prepare weekly report."}
    ]
    with client.app.state.SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(WorkflowVersion)) == 1
        assert session.scalar(select(func.count()).select_from(Execution)) == 0


def test_unsupported_generated_action_is_not_saved(client):
    result = generated_result()
    result.workflow.nodes[0].kind = "email.send"
    fake = FakeGenerator(result)
    client.app.state.workflow_generator_factory = lambda _settings: fake

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Email me the report."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "clarification_needed"
    assert body["validation"]["valid"] is False
    assert any(issue["code"] == "unsupported_tool" for issue in body["validation"]["issues"])
    with client.app.state.SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(Workflow)) == 0
        assert session.scalar(select(func.count()).select_from(Execution)) == 0


def test_refinement_creates_new_version_with_optimistic_revision(client):
    original = FakeGenerator(generated_result())
    client.app.state.workflow_generator_factory = lambda _settings: original
    created = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Create a task titled Prepare weekly report."},
    )
    workflow = created.json()["workflow"]

    refined_result = generated_result(title="Prepare monthly report")
    refined = FakeGenerator(refined_result)
    client.app.state.workflow_generator_factory = lambda _settings: refined
    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "workflow_id": workflow["id"],
            "expected_revision": workflow["revision"],
            "source_text": "Change the task title to Prepare monthly report.",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["workflow"]["revision"] == 2
    assert refined.calls[0][1]["existing_workflow"]["name"] == "Prepare weekly report"
    with client.app.state.SessionLocal() as session:
        assert session.scalar(select(func.count()).select_from(WorkflowVersion)) == 2
        assert session.scalar(select(func.count()).select_from(Execution)) == 0


def test_generation_request_rejects_empty_and_unknown_fields(client):
    empty = client.post(
        "/v1/workflows/generate", headers=client.member_headers, json={"schema_version": "v1"}
    )
    unknown = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Create a task", "execute_now": True},
    )
    assert empty.status_code == 422
    assert unknown.status_code == 422


def test_generation_can_use_owned_voice_transcript(client):
    fake = FakeGenerator(generated_result())
    client.app.state.workflow_generator_factory = lambda _settings: fake
    voice = client.post(
        "/v1/voice-sessions",
        headers=client.member_headers,
        json={"schema_version": "v1", "locale": "en"},
    )
    assert voice.status_code == 201
    message = client.post(
        f"/v1/voice-sessions/{voice.json()['id']}/messages",
        headers=client.member_headers,
        json={"schema_version": "v1", "role": "user", "text": "Create a weekly task"},
    )
    assert message.status_code == 201

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "voice_session_id": voice.json()["id"],
        },
    )

    assert response.status_code == 200
    assert fake.calls[0][0][0] == {"role": "user", "text": "Create a weekly task"}
    denied = client.post(
        "/v1/workflows/generate",
        headers=client.other_headers,
        json={"schema_version": "v1", "voice_session_id": voice.json()["id"]},
    )
    assert denied.status_code == 404


def test_empty_voice_session_explains_transcript_is_not_ready(client):
    voice = client.post(
        "/v1/voice-sessions",
        headers=client.member_headers,
        json={"schema_version": "v1", "locale": "en"},
    )
    assert voice.status_code == 201

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "voice_session_id": voice.json()["id"]},
    )

    assert response.status_code == 422
    assert "No saved speech transcript" in response.json()["detail"]


def test_generation_passes_workspace_knowledge_as_reference_context(client):
    fake = FakeGenerator(generated_result())
    client.app.state.workflow_generator_factory = lambda _settings: fake
    document = client.post(
        "/v1/knowledge/documents",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "title": "Refund policy",
            "content_text": "Refunds over 500 require manager review.",
        },
    )
    assert document.status_code == 201

    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "source_text": "Use the refund policy to create a task for refund review.",
        },
    )

    assert response.status_code == 200
    knowledge = fake.calls[0][1]["knowledge"]
    assert any(row["title"] == "Refund policy" for row in knowledge)
    assert any("manager review" in row["content"] for row in knowledge)
    assert response.json()["knowledge_sources"][0]["title"] == "Refund policy"


def test_generation_without_gemini_configuration_returns_clear_service_error(client):
    client.app.state.workflow_generator_factory = lambda settings: GeminiWorkflowGenerator(
        settings.gemini_api_key, settings.gemini_workflow_model
    )
    response = client.post(
        "/v1/workflows/generate",
        headers=client.member_headers,
        json={"schema_version": "v1", "source_text": "Create a workspace task."},
    )
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"].lower()


def test_google_adapter_requests_structured_schema_and_parses_result(monkeypatch):
    from types import SimpleNamespace

    from google import genai

    expected = generated_result().model_dump_json()
    captured = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(text=expected)

    class FakeClient:
        models = FakeModels()

        def __init__(self, **kwargs):
            captured["client_options"] = kwargs

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(genai, "Client", FakeClient)
    from gevax.workflow_generation import GeminiWorkflowGenerator

    result = GeminiWorkflowGenerator("test-key", "test-model").generate(
        [{"role": "user", "text": "Create a task titled Prepare weekly report"}]
    )

    assert result.workflow.name == "Prepare weekly report"
    assert captured["model"] == "test-model"
    assert captured["config"]["response_mime_type"] == "application/json"
    assert "properties" in captured["config"]["response_json_schema"]
    assert captured["closed"] is True


def test_evaluation_dataset_covers_required_scenarios():
    path = Path(__file__).parent / "data" / "workflow_generation_evaluation.json"
    cases = json.loads(path.read_text(encoding="utf-8"))
    assert len(cases) >= 8
    assert {case["source"] for case in cases} == {"text", "voice"}
    assert {"simple_text", "multi_step", "ambiguous", "missing_amount", "unsupported_integration"} <= {
        case["id"] for case in cases
    }
