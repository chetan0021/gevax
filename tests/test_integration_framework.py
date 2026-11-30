import copy

import pytest
from pydantic import ValidationError

from gevax.config import Settings
from gevax.integration_framework import (
    DEFAULT_CREDENTIAL_RESOLVER,
    DEFAULT_REGISTRY,
    CapabilityManifest,
    ExecutionContext,
    ProviderManifest,
    ProviderRegistry,
    SlackMessageInput,
    SlackMessageOutput,
    WorkspaceConnector,
    WorkspaceTaskCreateInput,
    WorkspaceTaskCreateOutput,
)
from gevax.integrations import IntegrationFailure
from gevax.security import Principal


def register_workspace(registry):
    connector = WorkspaceConnector()
    registry.register(
        connector,
        {"workspace.task.create": WorkspaceTaskCreateInput},
        {"workspace.task.create": WorkspaceTaskCreateOutput},
        {"workspace.task.create": "workspace.task.create"},
    )
    return connector


def test_registry_exposes_only_executable_workspace_and_implemented_provider_actions():
    catalog = DEFAULT_REGISTRY.tool_catalog()
    assert set(catalog) == {
        "workspace.task.create", "slack.message.send", "telegram.message.send",
        "github.issue.create", "discord.message.send", "notion.page.create",
        "google.sheets.rows.append",
    }
    assert catalog["slack.message.send"]["provider_key"] == "slack"
    assert catalog["slack.message.send"]["integration_key"] == "slack.webhook"
    assert catalog["workspace.task.create"]["provider_key"] == "gevax.workspace"
    assert catalog["workspace.task.create"]["integration_key"] == "workspace.task.create"
    assert DEFAULT_REGISTRY.capability("telegram.message.send").manifest.idempotency == "not_safe"
    assert DEFAULT_REGISTRY.capability("github.issue.create").manifest.required_permissions == ["Issues: write"]


def test_registry_rejects_duplicate_provider_registration():
    registry = ProviderRegistry()
    register_workspace(registry)
    with pytest.raises(ValueError, match="Duplicate provider key"):
        register_workspace(registry)


def test_registry_rejects_duplicate_capability_key():
    registry = ProviderRegistry()
    register_workspace(registry)
    original = WorkspaceConnector().manifest.model_dump(mode="python")
    duplicate_manifest = copy.deepcopy(original)
    duplicate_manifest["provider_key"] = "another.workspace"
    duplicate_manifest["display_name"] = "Another Workspace"
    duplicate_manifest["capabilities"][0]["provider_key"] = "another.workspace"

    class DuplicateCapabilityConnector(WorkspaceConnector):
        @property
        def manifest(self):
            return ProviderManifest.model_validate(duplicate_manifest)

    with pytest.raises(ValueError, match="Duplicate capability key"):
        registry.register(
            DuplicateCapabilityConnector(),
            {"workspace.task.create": WorkspaceTaskCreateInput},
            {"workspace.task.create": WorkspaceTaskCreateOutput},
            {"workspace.task.create": "other.task"},
        )


def test_manifest_validation_rejects_untrusted_extra_fields():
    with pytest.raises(ValidationError):
        CapabilityManifest.model_validate(
            {
                "key": "slack.message.send",
                "version": "1",
                "provider_key": "slack",
                "display_name": "Send Slack message",
                "kind": "action",
                "description": "Send a message",
                "input_schema": {},
                "output_schema": {},
                "risk": "external_communication",
                "timeout_seconds": 5,
                "retry_policy": {"max_attempts": 1},
                "idempotency": "not_safe",
                "arbitrary_python": "print('unsafe')",
            }
        )


def test_capability_input_is_strict_and_versioned():
    capability = DEFAULT_REGISTRY.capability("slack.message.send", "1")
    assert capability.validate_input({"text": "hello"}).text == "hello"
    with pytest.raises(ValidationError):
        capability.validate_input({"text": "hello", "webhook_url": "https://secret.invalid"})
    with pytest.raises(ValidationError):
        capability.validate_input({})
    with pytest.raises(IntegrationFailure, match="unsupported"):
        DEFAULT_REGISTRY.capability("slack.message.send", "999")


def test_output_validation_rejects_unexpected_fields_and_types():
    capability = DEFAULT_REGISTRY.capability("slack.message.send")
    assert capability.validate_output(
        SlackMessageOutput(provider="slack", http_status=200, duration_ms=1)
    ).http_status == 200
    with pytest.raises(ValidationError):
        capability.validate_output({"provider": "slack", "http_status": 200, "token": "secret"})


def test_registry_refuses_unimplemented_providers_as_executable():
    manifest = WorkspaceConnector().manifest.model_copy(update={"implemented": False})

    class PlannedConnector(WorkspaceConnector):
        @property
        def manifest(self):
            return manifest

    with pytest.raises(ValueError, match="Unimplemented providers"):
        ProviderRegistry().register(
            PlannedConnector(),
            {"workspace.task.create": WorkspaceTaskCreateInput},
            {"workspace.task.create": WorkspaceTaskCreateOutput},
            {"workspace.task.create": "workspace.task.create"},
        )


def test_registered_input_model_forbids_extra_fields():
    with pytest.raises(ValidationError):
        SlackMessageInput.model_validate({"text": "hello", "url": "https://example.test"})


def test_credential_resolver_accepts_only_allowlisted_provider_references():
    context = ExecutionContext(
        session=None,
        principal=Principal(user_id="user", workspace_id="workspace", role="owner"),
        settings=Settings(slack_webhook_url="secret-value"),
        connection=None,
        credential_resolver=DEFAULT_CREDENTIAL_RESOLVER,
    )
    with pytest.raises(IntegrationFailure, match="unavailable"):
        DEFAULT_CREDENTIAL_RESOLVER.resolve("env:ARBITRARY_SECRET", context)
    assert DEFAULT_CREDENTIAL_RESOLVER.resolve("env:GEVAX_SLACK_WEBHOOK_URL", context) == "secret-value"
    assert "env:GEVAX_TELEGRAM_BOT_TOKEN" in DEFAULT_CREDENTIAL_RESOLVER.ALLOWED_REFERENCES


def test_credential_resolver_missing_secret_returns_safe_error():
    context = ExecutionContext(
        session=None,
        principal=Principal(user_id="user", workspace_id="workspace", role="owner"),
        settings=Settings(slack_webhook_url=""),
        connection=None,
        credential_resolver=DEFAULT_CREDENTIAL_RESOLVER,
    )
    with pytest.raises(IntegrationFailure, match="not configured") as error:
        DEFAULT_CREDENTIAL_RESOLVER.resolve("env:GEVAX_SLACK_WEBHOOK_URL", context)
    assert "secret" not in str(error.value).lower()
