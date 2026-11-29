from dataclasses import replace

import httpx

from gevax.integrations import IntegrationFailure, send_slack_message, valid_slack_webhook
from gevax.models import ToolIntegration

WEBHOOK = "https://hooks.slack.com/services/T000/B000/secret"


def test_slack_webhook_url_is_restricted_to_https_slack_hosts():
    assert valid_slack_webhook(WEBHOOK)
    assert not valid_slack_webhook("http://hooks.slack.com/services/T/B/C")
    assert not valid_slack_webhook("https://example.com/services/T/B/C")
    assert not valid_slack_webhook("https://hooks.slack.com.evil.test/services/T/B/C")


def test_slack_adapter_validates_response_and_does_not_retry(monkeypatch):
    calls = []

    def post(*args, **kwargs):
        calls.append((args, kwargs))
        return httpx.Response(200, text="ok")

    monkeypatch.setattr("gevax.integrations.httpx.post", post)
    result = send_slack_message(WEBHOOK, "hello", 4)
    assert result.status_code == 200
    assert calls[0][1]["follow_redirects"] is False
    assert len(calls) == 1


def test_slack_adapter_does_not_report_provider_failure_as_success(monkeypatch):
    monkeypatch.setattr(
        "gevax.integrations.httpx.post", lambda *args, **kwargs: httpx.Response(429)
    )
    try:
        send_slack_message(WEBHOOK, "hello", 4)
    except IntegrationFailure as error:
        assert error.code == "rate_limited"
    else:
        raise AssertionError("429 must fail the integration operation")


def test_slack_adapter_maps_timeout_and_provider_errors(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr("gevax.integrations.httpx.post", timeout)
    try:
        send_slack_message(WEBHOOK, "hello", 4)
    except IntegrationFailure as error:
        assert error.code == "timeout"
    else:
        raise AssertionError("Timeout must fail the integration operation")

    monkeypatch.setattr(
        "gevax.integrations.httpx.post", lambda *args, **kwargs: httpx.Response(403)
    )
    try:
        send_slack_message(WEBHOOK, "hello", 4)
    except IntegrationFailure as error:
        assert error.code == "provider_error"
        assert error.status_code == 403
    else:
        raise AssertionError("Provider rejection must fail the integration operation")


def test_integration_endpoints_keep_credentials_server_side(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    status = client.get("/v1/integrations", headers=client.owner_headers)
    assert status.status_code == 200
    assert WEBHOOK not in status.text
    assert status.json()[0]["status"] == "not_configured"

    connected = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    assert connected.status_code == 200, connected.text
    assert connected.json()["status"] == "configured"
    assert WEBHOOK not in connected.text
    with client.app.state.SessionLocal() as session:
        row = session.query(ToolIntegration).one()
        assert WEBHOOK not in str(row.config_json)
        assert row.credential_ref == "env:GEVAX_SLACK_WEBHOOK_URL"

    calls = []
    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: (
            calls.append(args) or type("R", (), {"status_code": 200, "duration_ms": 14})()
        ),
    )
    tested = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert tested.status_code == 200, tested.text
    assert client.get("/v1/integrations", headers=client.owner_headers).json()[0]["status"] == "connected"
    assert calls and calls[0][0] == WEBHOOK
    assert WEBHOOK not in tested.text

    disconnected = client.delete("/v1/integrations/slack", headers=client.owner_headers)
    assert disconnected.status_code == 200
    assert (
        client.get("/v1/integrations", headers=client.owner_headers).json()[0]["status"]
        == "disconnected"
    )


def test_provider_catalog_is_backend_driven_and_does_not_advertise_planned_actions(client):
    catalog = client.get("/v1/integrations/catalog", headers=client.owner_headers)
    assert catalog.status_code == 200
    providers = {item["provider_key"]: item for item in catalog.json()}
    assert providers["slack"]["implemented"] is True
    assert [item["key"] for item in providers["slack"]["capabilities"]] == ["slack.message.send"]
    assert providers["google.calendar"]["implemented"] is False
    assert providers["google.calendar"]["capabilities"] == []
    assert providers["google.calendar"]["test_endpoint"] is None

    tools = client.get("/v1/tools", headers=client.owner_headers)
    assert {item["tool_key"] for item in tools.json()} == {
        "workspace.task.create", "slack.message.send"
    }
    assert all("google" not in item["tool_key"] for item in tools.json())


def test_generic_connection_and_activity_endpoints_are_workspace_scoped(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    configured = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    assert configured.status_code == 200
    row_id = client.get("/v1/integrations/connections", headers=client.owner_headers).json()[0]["integration_id"]
    assert row_id
    assert WEBHOOK not in client.get("/v1/integrations/connections", headers=client.owner_headers).text

    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 5})(),
    )
    tested = client.post(f"/v1/integrations/{row_id}/test", headers=client.owner_headers)
    assert tested.status_code == 200, tested.text
    activity = client.get(f"/v1/integrations/{row_id}/activity", headers=client.owner_headers)
    assert activity.status_code == 200
    assert {item["action"] for item in activity.json()} >= {
        "integration.connected", "integration.test_succeeded"
    }
    assert client.get(f"/v1/integrations/{row_id}/activity", headers=client.other_headers).status_code == 404
    assert client.delete(f"/v1/integrations/{row_id}", headers=client.other_headers).status_code == 404


def test_configured_slack_is_not_approval_ready_until_test_succeeds(client):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    configured = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    assert configured.json()["status"] == "configured"
    workflow = client.post("/v1/workflows", headers=client.member_headers, json={
        "schema_version": "v1", "name": "Tested Slack action",
        "required_integrations": ["slack.webhook"],
        "nodes": [{"key": "send", "kind": "slack.message.send", "config": {"text": "Hi"}}],
        "connections": [],
    })
    approval = client.post(
        f"/v1/workflows/{workflow.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 422


def test_workflow_cannot_store_slack_webhook_credentials(client):
    response = client.post("/v1/workflows", headers=client.member_headers, json={
        "schema_version": "v1", "name": "Reject secret field",
        "nodes": [{
            "key": "send", "kind": "slack.message.send",
            "config": {"text": "Hello", "webhook_url": WEBHOOK},
        }],
        "connections": [],
    })
    assert response.status_code == 422
    assert "secret" not in response.text


def test_failed_connection_test_does_not_leave_provider_connected(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 1})(),
    )
    assert client.post("/v1/integrations/slack/test", headers=client.owner_headers).status_code == 200

    def fail(*args):
        from gevax.integrations import IntegrationFailure

        raise IntegrationFailure("provider_error", "Slack rejected the message", 403)

    monkeypatch.setattr("gevax.integrations.send_slack_message", fail)
    failed = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert failed.status_code == 502
    connection = client.get("/v1/integrations/connections", headers=client.owner_headers).json()[0]
    assert connection["status"] == "error"


def test_slack_management_requires_admin(client):
    response = client.post(
        "/v1/integrations/slack/connect",
        headers=client.member_headers,
        json={"schema_version": "v1", "channel_label": "#test"},
    )
    assert response.status_code == 403


def test_slack_workflow_cannot_be_approved_without_integration(client):
    payload = {
        "schema_version": "v1",
        "name": "Notify Slack",
        "nodes": [{"key": "send", "kind": "slack.message.send", "config": {"text": "Hello"}}],
        "required_integrations": ["slack.webhook"],
        "connections": [],
    }
    created = client.post("/v1/workflows", headers=client.member_headers, json=payload)
    assert created.status_code == 201, created.text
    approval = client.post(
        f"/v1/workflows/{created.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 422
    assert "not connected" in approval.text


def test_approved_slack_workflow_records_real_adapter_result(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    connected = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    assert connected.status_code == 200
    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 27})(),
    )
    tested = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert tested.status_code == 200, tested.text
    workflow = client.post(
        "/v1/workflows",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "name": "Slack notification",
            "required_integrations": ["slack.webhook"],
            "nodes": [
                {
                    "key": "notify",
                    "kind": "slack.message.send",
                    "config": {"text": "Hello from GEVAX"},
                }
            ],
            "connections": [],
        },
    )
    assert workflow.status_code == 201, workflow.text
    approval = client.post(
        f"/v1/workflows/{workflow.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 201, approval.text
    approved = client.post(
        f"/v1/approvals/{approval.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert approved.status_code == 200
    execution = client.post(
        f"/v1/workflows/{workflow.json()['id']}/executions?approval_id={approval.json()['id']}",
        headers=client.member_headers,
    )
    assert execution.status_code == 201, execution.text
    assert execution.json()["status"] == "succeeded"
    assert execution.json()["steps"][0]["output"] == {
        "provider": "slack",
        "http_status": 200,
        "duration_ms": 27,
    }


def test_changed_webhook_credential_invalidates_approval(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 13})(),
    )
    client.post(
        "/v1/integrations/slack/connect", headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    tested = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert tested.status_code == 200
    workflow = client.post("/v1/workflows", headers=client.member_headers, json={
        "schema_version": "v1", "name": "Slack notification",
        "required_integrations": ["slack.webhook"],
        "nodes": [{"key": "notify", "kind": "slack.message.send", "config": {"text": "Hello"}}],
        "connections": [],
    })
    approval = client.post(f"/v1/workflows/{workflow.json()['id']}/approvals", headers=client.member_headers, json={"schema_version": "v1"})
    client.post(f"/v1/approvals/{approval.json()['id']}/decision", headers=client.owner_headers, json={"schema_version": "v1", "decision": "approve"})
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK + "-rotated")
    execution = client.post(f"/v1/workflows/{workflow.json()['id']}/executions?approval_id={approval.json()['id']}", headers=client.member_headers)
    assert execution.status_code == 409
    assert "Integration settings changed" in execution.text
    with client.app.state.SessionLocal() as session:
        from gevax.models import ApprovalRequest

        assert session.get(ApprovalRequest, approval.json()["id"]).status == "invalidated"


def test_failed_slack_delivery_is_recorded_as_failed_execution(client, monkeypatch):
    from gevax.integrations import IntegrationFailure

    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    client.post(
        "/v1/integrations/slack/connect", headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )

    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 9})(),
    )
    tested = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert tested.status_code == 200

    def fail(*args):
        raise IntegrationFailure("provider_error", "Slack rejected the message", 403)

    monkeypatch.setattr("gevax.integrations.send_slack_message", fail)
    workflow = client.post("/v1/workflows", headers=client.member_headers, json={
        "schema_version": "v1", "name": "Slack notification",
        "required_integrations": ["slack.webhook"],
        "nodes": [{"key": "notify", "kind": "slack.message.send", "config": {"text": "Hello"}}],
        "connections": [],
    })
    approval = client.post(f"/v1/workflows/{workflow.json()['id']}/approvals", headers=client.member_headers, json={"schema_version": "v1"})
    client.post(f"/v1/approvals/{approval.json()['id']}/decision", headers=client.owner_headers, json={"schema_version": "v1", "decision": "approve"})
    execution = client.post(f"/v1/workflows/{workflow.json()['id']}/executions?approval_id={approval.json()['id']}", headers=client.member_headers)
    assert execution.status_code == 201
    assert execution.json()["status"] == "failed"
    assert execution.json()["steps"][0]["status"] == "failed"
    assert execution.json()["steps"][0]["error"] == "provider_error"
