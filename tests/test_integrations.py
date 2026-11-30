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
        assert error.outcome_uncertain is True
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
        assert error.outcome_uncertain is False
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
        "workspace.task.create", "slack.message.send", "telegram.message.send",
        "github.issue.create", "discord.message.send", "notion.page.create",
        "google.sheets.rows.append",
    }
    assert providers["github"]["implemented"] is True
    assert providers["notion"]["implemented"] is True
    assert providers["google.sheets"]["implemented"] is True
    assert all(item["tool_key"] != "google.calendar" for item in tools.json())


def test_generic_connection_and_activity_endpoints_are_workspace_scoped(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    configured = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    assert configured.status_code == 200
    rows = client.get("/v1/integrations/connections", headers=client.owner_headers).json()
    row_id = next(row["integration_id"] for row in rows if row["provider_key"] == "slack")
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
    rows = client.get("/v1/integrations/connections", headers=client.owner_headers).json()
    connection = next(row for row in rows if row["provider_key"] == "slack")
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


def test_ambiguous_slack_timeout_is_recorded_as_outcome_uncertain(client, monkeypatch):
    client.app.state.settings = replace(client.app.state.settings, slack_webhook_url=WEBHOOK)
    client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#gevax-test"},
    )
    monkeypatch.setattr(
        "gevax.integrations.send_slack_message",
        lambda *args: type("R", (), {"status_code": 200, "duration_ms": 9})(),
    )
    assert client.post("/v1/integrations/slack/test", headers=client.owner_headers).status_code == 200

    def timeout_after_request(*_args):
        raise IntegrationFailure(
            "timeout", "Slack response timed out", outcome_uncertain=True
        )

    monkeypatch.setattr("gevax.integrations.send_slack_message", timeout_after_request)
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
                    "config": {"text": "Hello"},
                }
            ],
            "connections": [],
        },
    )
    approval = client.post(
        f"/v1/workflows/{workflow.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    client.post(
        f"/v1/approvals/{approval.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    execution = client.post(
        f"/v1/workflows/{workflow.json()['id']}/executions?approval_id={approval.json()['id']}",
        headers=client.member_headers,
    )

    assert execution.status_code == 201, execution.text
    assert execution.json()["status"] == "outcome_uncertain"
    assert execution.json()["steps"][0]["status"] == "outcome_uncertain"
    assert "check the provider" in execution.json()["error_summary"].lower()


def test_provider_requests_use_fixed_hosts_and_uncertain_posts_are_not_retried(monkeypatch):
    from gevax.integrations import IntegrationFailure, send_discord_message, valid_discord_webhook

    assert valid_discord_webhook("https://discord.com/api/webhooks/123456789012345678/token")
    assert not valid_discord_webhook("https://evil.example/api/webhooks/123456789012345678/token")
    calls = []

    def timeout(*args, **kwargs):
        calls.append((args, kwargs))
        raise httpx.ReadTimeout("sensitive request URL omitted")

    monkeypatch.setattr("gevax.integrations.httpx.request", timeout)
    try:
        send_discord_message(
            "https://discord.com/api/webhooks/123456789012345678/token", "approved", 2
        )
    except IntegrationFailure as error:
        assert error.outcome_uncertain is True
        assert error.code == "timeout"
    else:
        raise AssertionError("An unconfirmed webhook delivery must be uncertain")
    assert len(calls) == 1

    monkeypatch.setattr(
        "gevax.integrations.httpx.request",
        lambda *args, **kwargs: httpx.Response(200, json={"accepted": True}),
    )
    try:
        send_discord_message(
            "https://discord.com/api/webhooks/123456789012345678/token", "approved", 2
        )
    except IntegrationFailure as error:
        assert error.code == "invalid_response"
        assert error.outcome_uncertain is True
    else:
        raise AssertionError("A malformed post response cannot be reported as a definite failure")


def test_telegram_and_notion_mocked_connection_and_action_adapters(monkeypatch, caplog):
    from gevax.integrations import (
        create_notion_page,
        send_telegram_message,
        test_notion,
        test_telegram,
    )

    responses = [
        httpx.Response(200, json={"ok": True, "result": {"id": 7}}),
        httpx.Response(200, json={"ok": True, "result": {"message_id": 42}}),
        httpx.Response(200, json={"id": "notion-bot"}),
        httpx.Response(200, json={"id": "page-id", "url": "https://www.notion.so/page-id"}),
    ]
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr("gevax.integrations.httpx.request", request)
    telegram_token = "123456789:abcdefghijklmnopqrstuvwxyz_ABCDEFGHI"
    assert test_telegram(telegram_token).data["ok"] is True
    assert send_telegram_message(telegram_token, "12345", "approved").data["result"]["message_id"] == 42
    assert test_notion("ntn_secret_test").data["id"] == "notion-bot"
    page = create_notion_page("ntn_secret_test", "12345678-1234-1234-1234-123456789abc", "Demo", "Body")
    assert page.data["url"] == "https://www.notion.so/page-id"
    assert [call[0] for call in calls] == ["GET", "POST", "GET", "POST"]
    assert all("api.telegram.org" in call[1] or "api.notion.com" in call[1] for call in calls)
    assert "ntn_secret_test" not in caplog.text


def test_discord_mocked_webhook_test_and_post_response(monkeypatch):
    from gevax.integrations import send_discord_message, test_discord

    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return httpx.Response(
            200,
            json={"id": "discord-message" if method == "POST" else "discord-webhook"},
        )

    monkeypatch.setattr("gevax.integrations.httpx.request", request)
    webhook = "https://discord.com/api/webhooks/123456789012345678/secret-token"
    assert test_discord(webhook).data["id"] == "discord-webhook"
    assert send_discord_message(webhook, "approved").data["id"] == "discord-message"
    assert calls[0][0] == "GET"
    assert calls[1][0] == "POST" and calls[1][1].endswith("?wait=true")
    assert "secret-token" not in str(calls[1][2])


def test_google_sheets_append_uses_literal_raw_values_and_validates_range(monkeypatch):
    from gevax.integrations import IntegrationFailure, append_google_sheets_rows

    monkeypatch.setattr("gevax.integrations._google_sheets_access_token", lambda _value: "opaque-token")
    calls = []

    def request(*args, **kwargs):
        calls.append((args, kwargs))
        return httpx.Response(
            200,
            json={"updates": {"updatedRange": "Sheet1!A1:B1", "updatedRows": 1}},
        )

    monkeypatch.setattr("gevax.integrations.httpx.request", request)
    response = append_google_sheets_rows(
        "{}", "abcdefghijklmnopqrstuv1234567890", "Sheet1!A:B", [["=1+1", 2]]
    )
    assert response.data["updatedRange"] == "Sheet1!A1:B1"
    assert calls[0][1]["json"]["values"][0][0] == "=1+1"
    assert "valueInputOption=RAW" in calls[0][0][1]
    assert calls[0][1]["headers"]["Authorization"] == "Bearer opaque-token"
    try:
        append_google_sheets_rows(
            "{}", "abcdefghijklmnopqrstuv1234567890", "Sheet1!A:B?valueInputOption=USER_ENTERED", [[1]]
        )
    except IntegrationFailure as error:
        assert error.code == "invalid_parameters"
    else:
        raise AssertionError("Untrusted A1 ranges must not accept URL/query syntax")


def test_github_marketplace_connection_never_returns_or_persists_token(client, monkeypatch):
    token = "ghp_test_only_do_not_use_as_real_credential"
    client.app.state.settings = replace(
        client.app.state.settings,
        github_token=token,
        github_repository="chetan0021/gevax",
    )
    connected = client.post("/v1/integrations/github/connect", headers=client.owner_headers)
    assert connected.status_code == 200, connected.text
    assert connected.json()["status"] == "configured"
    assert token not in connected.text
    from gevax.models import ToolIntegration

    with client.app.state.SessionLocal() as session:
        row = session.query(ToolIntegration).filter_by(tool_key="github.issues").one()
        assert row.credential_ref == "env:GEVAX_GITHUB_TOKEN"
        assert token not in str(row.config_json)

    monkeypatch.setattr(
        "gevax.integrations.httpx.request",
        lambda *args, **kwargs: httpx.Response(200, json={"full_name": "chetan0021/gevax"}),
    )
    tested = client.post(
        f"/v1/integrations/{row.id}/test", headers=client.owner_headers
    )
    assert tested.status_code == 200, tested.text
    assert token not in tested.text
    connection = next(
        item for item in client.get("/v1/integrations/connections", headers=client.owner_headers).json()
        if item["provider_key"] == "github"
    )
    assert connection["status"] == "connected"


def test_provider_connect_requires_local_credential_and_does_not_accept_browser_secrets(client):
    missing = client.post("/v1/integrations/telegram/connect", headers=client.owner_headers)
    assert missing.status_code == 503
    assert "token" not in missing.text.lower()
    rejected = client.post(
        "/v1/integrations/telegram/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "bot_token": "must-not-be-accepted"},
    )
    assert rejected.status_code == 422
    assert "must-not-be-accepted" not in rejected.text


def test_github_action_requires_approval_is_logged_and_cannot_duplicate(client, monkeypatch):
    token = "ghp_test_only_do_not_use_as_real_credential"
    client.app.state.settings = replace(
        client.app.state.settings,
        github_token=token,
        github_repository="chetan0021/gevax",
    )
    client.post("/v1/integrations/github/connect", headers=client.owner_headers)
    monkeypatch.setattr(
        "gevax.integrations.httpx.request",
        lambda method, url, **kwargs: (
            httpx.Response(200, json={"full_name": "chetan0021/gevax"})
            if method == "GET"
            else httpx.Response(201, json={"number": 501, "html_url": "https://github.com/chetan0021/gevax/issues/501"})
        ),
    )
    connections = client.get("/v1/integrations/connections", headers=client.owner_headers).json()
    connection_id = next(item["integration_id"] for item in connections if item["provider_key"] == "github")
    assert client.post(f"/v1/integrations/{connection_id}/test", headers=client.owner_headers).status_code == 200
    workflow = client.post(
        "/v1/workflows",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "name": "Create an issue",
            "required_integrations": ["github.issues"],
            "nodes": [{"key": "issue", "kind": "github.issue.create", "config": {"title": "Demo issue", "body": "Created by test"}}],
            "connections": [],
        },
    )
    approval = client.post(
        f"/v1/workflows/{workflow.json()['id']}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1"},
    )
    assert approval.status_code == 201, approval.text
    decision = client.post(
        f"/v1/approvals/{approval.json()['id']}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve"},
    )
    assert decision.status_code == 200
    path = f"/v1/workflows/{workflow.json()['id']}/executions?approval_id={approval.json()['id']}"
    executed = client.post(path, headers=client.member_headers)
    assert executed.status_code == 201, executed.text
    assert executed.json()["status"] == "succeeded"
    assert executed.json()["steps"][0]["output"]["issue_number"] == 501
    assert client.post(path, headers=client.member_headers).status_code == 409
    history = client.get(
        f"/v1/integrations/{connection_id}/executions", headers=client.owner_headers
    )
    assert history.status_code == 200
    assert history.json()[0]["status"] == "succeeded"
    assert history.json()[0]["reconciliation_required"] is False
