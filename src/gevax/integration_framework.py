"""Provider registry and shared connector contracts for executable integrations.

Only trusted Python manifests/connectors are loaded. Database rows hold connection
state; they never define executable providers or capabilities.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from gevax import integrations as integration_adapters
from gevax.config import Settings
from gevax.integrations import (
    IntegrationFailure,
    SlackResult,
    slack_fingerprint,
    valid_slack_webhook,
)
from gevax.models import ToolIntegration, WorkspaceTask
from gevax.security import Principal


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkspaceTaskCreateInput(StrictModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=2000)


class WorkspaceTaskCreateOutput(StrictModel):
    task_id: str = Field(min_length=1, max_length=36)


class SlackMessageInput(StrictModel):
    text: str = Field(min_length=1, max_length=3000)


class SlackMessageOutput(StrictModel):
    provider: Literal["slack"] = "slack"
    http_status: int = Field(ge=200, le=299)
    duration_ms: int = Field(ge=0)


class SlackConnectionTestOutput(StrictModel):
    status: Literal["ok"] = "ok"
    provider: Literal["slack"] = "slack"
    http_status: int = Field(ge=200, le=299)
    duration_ms: int = Field(ge=0)


class RetryPolicy(StrictModel):
    max_attempts: int = Field(ge=1, le=5)
    retryable_status_codes: list[int] = Field(default_factory=list, max_length=10)
    retry_after_header: bool = False


class CapabilityManifest(StrictModel):
    key: str = Field(min_length=3, max_length=120, pattern=r"^[a-z][a-z0-9_.-]+$")
    version: str = Field(min_length=1, max_length=32)
    provider_key: str = Field(min_length=2, max_length=80)
    display_name: str = Field(min_length=1, max_length=120)
    kind: Literal["action", "trigger"]
    description: str = Field(min_length=1, max_length=500)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    required_permissions: list[str] = Field(default_factory=list, max_length=40)
    risk: Literal["read", "write", "destructive", "external_communication"]
    timeout_seconds: int = Field(ge=1, le=120)
    retry_policy: RetryPolicy
    idempotency: Literal["safe", "provider_key", "not_safe"]
    requires_approval: bool = True


class ProviderManifest(StrictModel):
    provider_key: str = Field(min_length=2, max_length=80, pattern=r"^[a-z][a-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    connector_version: str = Field(min_length=1, max_length=32)
    authentication_method: str = Field(min_length=1, max_length=80)
    documentation_url: str = Field(min_length=1, max_length=500)
    connection_required: bool = True
    connection_setup: Literal["local_configuration", "oauth", "none"] = "oauth"
    configure_endpoint: str | None = None
    test_endpoint: str | None = None
    disconnect_endpoint: str | None = None
    implemented: bool = True
    capabilities: list[CapabilityManifest] = Field(max_length=100)


class ConnectionHealth(StrictModel):
    status: Literal["connected", "configured", "not_configured", "credential_changed", "disconnected", "error"]
    checked_at: datetime | None = None
    error_code: str | None = None


class UnsupportedConnectorOperation(Exception):
    """Raised when a provider has not implemented an optional lifecycle operation."""


@dataclass(frozen=True)
class ExecutionContext:
    session: Session
    principal: Principal
    settings: Settings
    connection: ToolIntegration | None
    credential_resolver: CredentialResolver
    execution_id: str | None = None


class CredentialResolver(ABC):
    @abstractmethod
    def resolve(self, reference: str | None, context: ExecutionContext) -> str:
        """Resolve a backend-only reference. Implementations must never log or return it to APIs."""


class SettingsCredentialResolver(CredentialResolver):
    """Development resolver restricted to the existing Slack environment setting."""

    ALLOWED_REFERENCES: ClassVar[set[str]] = {"env:GEVAX_SLACK_WEBHOOK_URL"}

    def resolve(self, reference: str | None, context: ExecutionContext) -> str:
        if reference not in self.ALLOWED_REFERENCES:
            raise IntegrationFailure("credential_unavailable", "Integration credential is unavailable")
        secret = getattr(context.settings, "slack_webhook_url", "")
        if not secret:
            raise IntegrationFailure("not_configured", "Slack is not configured on this server")
        return secret


class IntegrationConnector(ABC):
    """Common lifecycle and execution contract implemented by trusted connectors."""

    @property
    @abstractmethod
    def manifest(self) -> ProviderManifest:
        raise NotImplementedError

    def start_authorization(self, *_: Any, **__: Any) -> dict[str, Any]:
        raise UnsupportedConnectorOperation("Authorization is not implemented for this provider")

    def complete_authorization(self, *_: Any, **__: Any) -> dict[str, Any]:
        raise UnsupportedConnectorOperation("Authorization is not implemented for this provider")

    @abstractmethod
    def check_connection(self, context: ExecutionContext) -> ConnectionHealth:
        raise NotImplementedError

    @abstractmethod
    def execute(
        self, capability_key: str, payload: BaseModel, context: ExecutionContext
    ) -> BaseModel:
        raise NotImplementedError

    def connection_status(self, context: ExecutionContext) -> ConnectionHealth:
        return self.check_connection(context)

    def test_connection(self, context: ExecutionContext, *_: Any, **__: Any) -> BaseModel:
        raise UnsupportedConnectorOperation("Connection testing is not implemented for this provider")

    def disconnect(self, context: ExecutionContext) -> dict[str, Any]:
        if context.connection is None:
            return {"status": "disconnected", "revoked_remotely": False}
        context.connection.enabled = False
        return {"status": "disconnected", "revoked_remotely": False}


class WorkspaceConnector(IntegrationConnector):
    def __init__(self):
        self._manifest = ProviderManifest(
            provider_key="gevax.workspace",
            display_name="GEVAX Workspace",
            category="Workspace",
            description="Create tasks inside the current GEVAX workspace.",
            connector_version="1",
            authentication_method="current_workspace_context",
            documentation_url="/docs/API.md",
            connection_required=False,
            connection_setup="none",
            capabilities=[
                CapabilityManifest(
                    key="workspace.task.create",
                    version="1",
                    provider_key="gevax.workspace",
                    display_name="Create workspace task",
                    kind="action",
                    description="Create a persistent task in the current workspace.",
                    input_schema=WorkspaceTaskCreateInput.model_json_schema(),
                    output_schema=WorkspaceTaskCreateOutput.model_json_schema(),
                    risk="write",
                    timeout_seconds=5,
                    retry_policy=RetryPolicy(max_attempts=1),
                    idempotency="not_safe",
                )
            ],
        )

    @property
    def manifest(self) -> ProviderManifest:
        return self._manifest

    def check_connection(self, context: ExecutionContext) -> ConnectionHealth:
        return ConnectionHealth(status="connected", checked_at=datetime.now(UTC))

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "workspace.task.create" or not isinstance(payload, WorkspaceTaskCreateInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        with context.session.begin_nested():
            task = WorkspaceTask(
                workspace_id=context.principal.workspace_id,
                created_by=context.principal.user_id,
                title=payload.title.strip(),
                description=payload.description,
                source_execution_id=context.execution_id,
            )
            context.session.add(task)
            context.session.flush()
        return WorkspaceTaskCreateOutput(task_id=task.id)


class SlackWebhookConnector(IntegrationConnector):
    def __init__(self, sender=None):
        self._sender = sender
        self._manifest = ProviderManifest(
            provider_key="slack",
            display_name="Slack Incoming Webhook",
            category="Communication",
            description="Post a message to the Slack channel configured by this webhook.",
            connector_version="1",
            authentication_method="backend_configured_webhook",
            documentation_url="https://api.slack.com/messaging/webhooks",
            connection_setup="local_configuration",
            configure_endpoint="/v1/integrations/slack/connect",
            test_endpoint="/v1/integrations/slack/test",
            disconnect_endpoint="/v1/integrations/slack",
            capabilities=[
                CapabilityManifest(
                    key="slack.message.send",
                    version="1",
                    provider_key="slack",
                    display_name="Send Slack message",
                    kind="action",
                    description="Post an approved message to the configured Slack channel.",
                    input_schema=SlackMessageInput.model_json_schema(),
                    output_schema=SlackMessageOutput.model_json_schema(),
                    risk="external_communication",
                    timeout_seconds=30,
                    retry_policy=RetryPolicy(max_attempts=1),
                    idempotency="not_safe",
                )
            ],
        )

    @property
    def manifest(self) -> ProviderManifest:
        return self._manifest

    def _credential(self, context: ExecutionContext) -> str:
        if context.connection is None:
            raise IntegrationFailure("not_connected", "Slack is not connected to this workspace")
        if not context.connection.enabled:
            raise IntegrationFailure("not_connected", "Slack is disconnected")
        secret = context.credential_resolver.resolve(context.connection.credential_ref, context)
        if not valid_slack_webhook(secret):
            raise IntegrationFailure("invalid_configuration", "Slack configuration is invalid")
        if context.connection.config_json.get("credential_fingerprint") != slack_fingerprint(secret):
            raise IntegrationFailure("credential_changed", "Slack configuration changed; reconnect it")
        return secret

    def check_connection(self, context: ExecutionContext) -> ConnectionHealth:
        row = context.connection
        if row is None:
            return ConnectionHealth(status="not_configured")
        if not row.enabled:
            return ConnectionHealth(status="disconnected")
        secret = getattr(context.settings, "slack_webhook_url", "")
        if not secret:
            return ConnectionHealth(status="not_configured")
        if row.config_json.get("credential_fingerprint") != slack_fingerprint(secret):
            return ConnectionHealth(status="credential_changed")
        if row.config_json.get("last_test_error"):
            return ConnectionHealth(
                status="error",
                checked_at=(
                    datetime.fromisoformat(row.config_json["last_test_at"])
                    if row.config_json.get("last_test_at")
                    else None
                ),
                error_code=row.config_json["last_test_error"],
            )
        tested = row.config_json.get("last_tested_at")
        if not tested:
            return ConnectionHealth(status="configured")
        return ConnectionHealth(status="connected", checked_at=datetime.fromisoformat(tested))

    def test_connection(self, context: ExecutionContext, message: str | None = None) -> SlackResult:
        secret = self._credential(context)
        sender = self._sender or integration_adapters.send_slack_message
        if message is None:
            label = context.connection.config_json.get("channel_label", "configured channel")
            message = f"GEVAX connection test: Slack is connected to {label}."
        return sender(secret, message, context.settings.slack_timeout_seconds)

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "slack.message.send" or not isinstance(payload, SlackMessageInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        result = self.test_connection(context, payload.text)
        return SlackMessageOutput(
            provider="slack", http_status=result.status_code, duration_ms=result.duration_ms
        )


@dataclass(frozen=True)
class RegisteredCapability:
    manifest: CapabilityManifest
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    integration_key: str

    def validate_input(self, payload: dict[str, Any]) -> BaseModel:
        return self.input_model.model_validate(payload)

    def validate_output(self, output: BaseModel | dict[str, Any]) -> BaseModel:
        return self.output_model.model_validate(output)


class ProviderRegistry:
    def __init__(self):
        self._connectors: dict[str, IntegrationConnector] = {}
        self._capabilities: dict[str, RegisteredCapability] = {}
        self._planned: dict[str, ProviderManifest] = {}

    def add_planned(self, manifest: ProviderManifest) -> None:
        if manifest.implemented or manifest.capabilities:
            raise ValueError("Planned catalog entries cannot declare executable capabilities")
        if manifest.provider_key in self._connectors or manifest.provider_key in self._planned:
            raise ValueError(f"Duplicate provider key: {manifest.provider_key}")
        self._planned[manifest.provider_key] = manifest

    def validate(self) -> None:
        """Fail startup if trusted manifests and executable registrations diverge."""
        seen_capabilities: set[str] = set()
        for provider_key, connector in self._connectors.items():
            manifest = connector.manifest
            if manifest.provider_key != provider_key or not manifest.implemented:
                raise ValueError(f"Invalid executable provider registration: {provider_key}")
            for item in manifest.capabilities:
                if item.key in seen_capabilities:
                    raise ValueError(f"Duplicate capability key: {item.key}")
                seen_capabilities.add(item.key)
                registered = self._capabilities.get(item.key)
                if registered is None or item.provider_key != provider_key:
                    raise ValueError(f"Capability registry is inconsistent: {item.key}")
                if (
                    item.input_schema != registered.input_model.model_json_schema()
                    or item.output_schema != registered.output_model.model_json_schema()
                ):
                    raise ValueError(f"Capability schema changed without version registration: {item.key}")
        if seen_capabilities != set(self._capabilities):
            raise ValueError("Capability registry contains an unmanifested action")
        if set(self._planned) & set(self._connectors):
            raise ValueError("Provider is registered as both planned and implemented")

    def register(
        self,
        connector: IntegrationConnector,
        input_models: dict[str, type[BaseModel]],
        output_models: dict[str, type[BaseModel]],
        integration_keys: dict[str, str],
    ) -> None:
        manifest = connector.manifest
        if manifest.provider_key in self._connectors:
            raise ValueError(f"Duplicate provider key: {manifest.provider_key}")
        if not manifest.implemented:
            raise ValueError("Unimplemented providers cannot be registered as executable")
        staged: dict[str, RegisteredCapability] = {}
        for capability in manifest.capabilities:
            if capability.provider_key != manifest.provider_key:
                raise ValueError(f"Capability {capability.key} has a mismatched provider key")
            if capability.key in self._capabilities or capability.key in staged:
                raise ValueError(f"Duplicate capability key: {capability.key}")
            try:
                input_model = input_models[capability.key]
                output_model = output_models[capability.key]
                input_schema = input_model.model_json_schema()
                output_schema = output_model.model_json_schema()
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Capability {capability.key} has invalid schemas") from exc
            if capability.input_schema != input_schema or capability.output_schema != output_schema:
                raise ValueError(f"Capability {capability.key} schema does not match its strict models")
            if capability.key not in integration_keys:
                raise ValueError(f"Capability {capability.key} has no integration key")
            staged[capability.key] = RegisteredCapability(
                capability,
                input_model,
                output_model,
                integration_keys[capability.key],
            )
        self._connectors[manifest.provider_key] = connector
        self._capabilities.update(staged)

    def connector_for(self, provider_key: str) -> IntegrationConnector:
        try:
            return self._connectors[provider_key]
        except KeyError:
            raise IntegrationFailure("unsupported_provider", "Provider is not implemented") from None

    def capability(self, key: str, version: str | None = None) -> RegisteredCapability:
        try:
            capability = self._capabilities[key]
        except KeyError:
            raise IntegrationFailure("unsupported_capability", "Capability is not implemented") from None
        if version is not None and version != capability.manifest.version:
            raise IntegrationFailure("unsupported_capability_version", "Capability version is unsupported")
        return capability

    def connector_for_capability(self, key: str) -> IntegrationConnector:
        return self.connector_for(self.capability(key).manifest.provider_key)

    def manifests(self) -> list[ProviderManifest]:
        return [self._connectors[key].manifest for key in sorted(self._connectors)]

    def catalog_manifests(self) -> list[ProviderManifest]:
        entries = {manifest.provider_key: manifest for manifest in self.manifests()}
        entries.update(self._planned)
        return [entries[key] for key in sorted(entries)]

    def capabilities(self) -> list[CapabilityManifest]:
        return [self._capabilities[key].manifest for key in sorted(self._capabilities)]

    def integration_keys(self) -> set[str]:
        return {item.integration_key for item in self._capabilities.values()}

    def tool_catalog(self) -> dict[str, dict[str, Any]]:
        return {
            key: {
                "description": item.manifest.description,
                "provider_key": item.manifest.provider_key,
                "integration_key": item.integration_key,
                "capability_version": item.manifest.version,
                "display_name": item.manifest.display_name,
                "risk": item.manifest.risk,
                "idempotency": item.manifest.idempotency,
                "input_schema": item.manifest.input_schema,
                "output_schema": item.manifest.output_schema,
                "requires_approval": item.manifest.requires_approval,
            }
            for key, item in sorted(self._capabilities.items())
        }


def integration_registry(slack_sender=None) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(
        WorkspaceConnector(),
        {"workspace.task.create": WorkspaceTaskCreateInput},
        {"workspace.task.create": WorkspaceTaskCreateOutput},
        {"workspace.task.create": "workspace.task.create"},
    )
    registry.register(
        SlackWebhookConnector(sender=slack_sender),
        {"slack.message.send": SlackMessageInput},
        {"slack.message.send": SlackMessageOutput},
        {"slack.message.send": "slack.webhook"},
    )
    return registry


def planned_provider_manifests() -> list[ProviderManifest]:
    return [
        ProviderManifest(
            provider_key=key,
            display_name=name,
            category=category,
            description=description,
            connector_version="planned",
            authentication_method="not available",
            documentation_url=url,
            connection_required=True,
            implemented=False,
            capabilities=[],
        )
        for key, name, category, description, url in (
            ("google.calendar", "Google Calendar", "Productivity", "Calendar events and availability.", "https://developers.google.com/workspace/calendar/api"),
            ("google.gmail", "Gmail", "Productivity", "Email search, reading and sending.", "https://developers.google.com/workspace/gmail/api"),
            ("google.drive", "Google Drive", "Storage", "Find and manage Drive files.", "https://developers.google.com/workspace/drive/api"),
            ("microsoft.graph", "Microsoft 365", "Productivity", "Outlook, OneDrive, Excel, SharePoint and Teams APIs.", "https://learn.microsoft.com/graph"),
            ("github", "GitHub", "Developer tools", "Repository and issue automation.", "https://docs.github.com/en/rest"),
            ("jira", "Jira", "Project management", "Issue and project automation.", "https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/"),
            ("notion", "Notion", "Productivity", "Pages and database content.", "https://developers.notion.com/"),
        )
    ]


def configuration_revision(config: dict[str, Any]) -> str:
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


DEFAULT_REGISTRY = integration_registry()
for _planned_manifest in planned_provider_manifests():
    DEFAULT_REGISTRY.add_planned(_planned_manifest)
DEFAULT_REGISTRY.validate()
DEFAULT_CREDENTIAL_RESOLVER = SettingsCredentialResolver()


def validate_capability_input(key: str, payload: dict[str, Any], version: str | None = None) -> BaseModel:
    capability = DEFAULT_REGISTRY.capability(key, version)
    try:
        return capability.validate_input(payload)
    except ValidationError as exc:
        raise IntegrationFailure("invalid_parameters", "Capability parameters are invalid") from exc


def dispatch_capability(
    key: str,
    payload: dict[str, Any],
    context: ExecutionContext,
    version: str | None = None,
) -> dict[str, Any]:
    capability = DEFAULT_REGISTRY.capability(key, version)
    parsed = validate_capability_input(key, payload, version)
    connector = DEFAULT_REGISTRY.connector_for(capability.manifest.provider_key)
    result = connector.execute(key, parsed, context)
    try:
        validated = capability.validate_output(result)
    except ValidationError as exc:
        raise IntegrationFailure("invalid_provider_response", "Integration returned an invalid response") from exc
    return validated.model_dump(mode="json")

