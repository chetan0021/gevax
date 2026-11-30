"""Provider registry and shared connector contracts for executable integrations.

Only trusted Python manifests/connectors are loaded. Database rows hold connection
state; they never define executable providers or capabilities.
"""

from __future__ import annotations

import hashlib
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)
from sqlalchemy.orm import Session

from gevax import integrations as integration_adapters
from gevax.config import Settings
from gevax.integrations import (
    IntegrationFailure,
    ProviderResult,
    SlackResult,
    append_google_sheets_rows,
    create_github_issue,
    create_notion_page,
    secret_fingerprint,
    send_discord_message,
    send_telegram_message,
    slack_fingerprint,
    test_discord,
    test_github,
    test_google_sheets,
    test_notion,
    test_telegram,
    valid_discord_webhook,
    valid_github_repository,
    valid_slack_webhook,
    valid_telegram_token,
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


class TelegramMessageInput(StrictModel):
    chat_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=4096)


class TelegramMessageOutput(StrictModel):
    provider: Literal["telegram"] = "telegram"
    http_status: int = Field(ge=200, le=299)
    message_id: int = Field(ge=1)
    duration_ms: int = Field(ge=0)


class GitHubIssueInput(StrictModel):
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(default="", max_length=60000)


class GitHubIssueOutput(StrictModel):
    provider: Literal["github"] = "github"
    http_status: int = Field(ge=200, le=299)
    issue_number: int = Field(ge=1)
    issue_url: str = Field(min_length=1, max_length=2048)
    duration_ms: int = Field(ge=0)


class DiscordMessageInput(StrictModel):
    text: str = Field(min_length=1, max_length=2000)


class DiscordMessageOutput(StrictModel):
    provider: Literal["discord"] = "discord"
    http_status: int = Field(ge=200, le=299)
    message_id: str = Field(min_length=1, max_length=40)
    duration_ms: int = Field(ge=0)


class NotionPageInput(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=2000)


class NotionPageOutput(StrictModel):
    provider: Literal["notion"] = "notion"
    http_status: int = Field(ge=200, le=299)
    page_id: str = Field(min_length=1, max_length=40)
    page_url: str = Field(min_length=1, max_length=2048)
    duration_ms: int = Field(ge=0)


class GoogleSheetsAppendInput(StrictModel):
    range: str = Field(min_length=3, max_length=240)
    values: list[list[StrictStr | StrictInt | StrictFloat | StrictBool | None]] = Field(min_length=1, max_length=50)

    @field_validator("values")
    @classmethod
    def validate_cells(cls, rows):
        if any(not row or len(row) > 20 for row in rows) or sum(map(len, rows)) > 500:
            raise ValueError("Sheets writes are limited to 20 columns per row and 500 cells")
        return rows


class GoogleSheetsAppendOutput(StrictModel):
    provider: Literal["google.sheets"] = "google.sheets"
    http_status: int = Field(ge=200, le=299)
    updated_range: str = Field(min_length=1, max_length=240)
    updated_rows: int = Field(ge=0, le=50)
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
    configuration_variables: list[str] = Field(default_factory=list, max_length=20)
    configure_endpoint: str | None = None
    test_endpoint: str | None = None
    disconnect_endpoint: str | None = None
    implemented: bool = True
    capabilities: list[CapabilityManifest] = Field(max_length=100)


class ConnectionHealth(StrictModel):
    status: Literal[
        "connected",
        "configured",
        "not_configured",
        "credential_changed",
        "disconnected",
        "reauthorization_required",
        "error",
    ]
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
    """Development resolver restricted to explicitly supported provider settings."""

    ALLOWED_REFERENCES: ClassVar[dict[str, str]] = {
        "env:GEVAX_SLACK_WEBHOOK_URL": "slack_webhook_url",
        "env:GEVAX_TELEGRAM_BOT_TOKEN": "telegram_bot_token",
        "env:GEVAX_GITHUB_TOKEN": "github_token",
        "env:GEVAX_DISCORD_WEBHOOK_URL": "discord_webhook_url",
        "env:GEVAX_NOTION_TOKEN": "notion_token",
        "env:GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON": "google_sheets_service_account_json",
    }

    def resolve(self, reference: str | None, context: ExecutionContext) -> str:
        attribute = self.ALLOWED_REFERENCES.get(reference or "")
        if attribute is None:
            raise IntegrationFailure("credential_unavailable", "Integration credential is unavailable")
        secret = getattr(context.settings, attribute, "")
        if not secret:
            raise IntegrationFailure("not_configured", "Provider credentials are not configured on this server")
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
            configuration_variables=["GEVAX_SLACK_WEBHOOK_URL"],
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


class EnvironmentConnector(IntegrationConnector):
    """Connector whose credential and fixed destination are held in local .env settings."""

    settings_attribute: ClassVar[str]
    credential_reference: ClassVar[str]
    public_setting_attributes: ClassVar[tuple[str, ...]] = ()

    def __init__(self):
        self._manifest = self.build_manifest()

    @abstractmethod
    def build_manifest(self) -> ProviderManifest:
        raise NotImplementedError

    @property
    def manifest(self) -> ProviderManifest:
        return self._manifest

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        secret = getattr(settings, self.settings_attribute, "")
        if not secret:
            raise IntegrationFailure("not_configured", "Provider credentials are not configured locally")
        public = {name: getattr(settings, name, "") for name in self.public_setting_attributes}
        return self.credential_reference, secret, public, self.manifest.display_name

    def _secret(self, context: ExecutionContext) -> str:
        row = context.connection
        if row is None or not row.enabled:
            raise IntegrationFailure("not_connected", f"{self.manifest.display_name} is not connected")
        secret = context.credential_resolver.resolve(row.credential_ref, context)
        expected = self.connection_fingerprint(secret, row.config_json)
        if row.config_json.get("credential_fingerprint") != expected:
            raise IntegrationFailure("credential_changed", f"{self.manifest.display_name} configuration changed; reconnect")
        return secret

    def connection_fingerprint(self, secret: str, config: dict[str, Any]) -> str:
        public = {name: config.get(name, "") for name in self.public_setting_attributes}
        return secret_fingerprint(secret + "\0" + json.dumps(public, sort_keys=True))

    def check_connection(self, context: ExecutionContext) -> ConnectionHealth:
        row = context.connection
        if row is None:
            return ConnectionHealth(status="not_configured")
        if not row.enabled:
            return ConnectionHealth(status="disconnected")
        secret = getattr(context.settings, self.settings_attribute, "")
        if not secret:
            return ConnectionHealth(status="not_configured")
        if row.config_json.get("credential_fingerprint") != self.connection_fingerprint(
            secret, row.config_json
        ):
            return ConnectionHealth(status="credential_changed")
        if row.config_json.get("last_test_error"):
            checked = row.config_json.get("last_test_at")
            return ConnectionHealth(
                status="error",
                checked_at=datetime.fromisoformat(checked) if checked else None,
                error_code=row.config_json["last_test_error"],
            )
        tested = row.config_json.get("last_tested_at")
        return ConnectionHealth(
            status="connected" if tested else "configured",
            checked_at=datetime.fromisoformat(tested) if tested else None,
        )

    @abstractmethod
    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        raise NotImplementedError

    def test_connection(self, context: ExecutionContext, *_: Any, **__: Any) -> ProviderResult:
        return self._test(self._secret(context), context)

    def _action_context(self, context: ExecutionContext) -> tuple[str, dict[str, Any]]:
        return self._secret(context), context.connection.config_json


class TelegramConnector(EnvironmentConnector):
    settings_attribute = "telegram_bot_token"
    credential_reference = "env:GEVAX_TELEGRAM_BOT_TOKEN"

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        values = super().connection_configuration(settings)
        if not valid_telegram_token(values[1]):
            raise IntegrationFailure("invalid_configuration", "Telegram bot token is invalid")
        return values

    def build_manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_key="telegram", display_name="Telegram Bot", category="Communication",
            description="Send an approved message to a Telegram chat using a bot token.",
            connector_version="1", authentication_method="bot_token",
            documentation_url="https://core.telegram.org/bots/api", connection_setup="local_configuration",
            configuration_variables=["GEVAX_TELEGRAM_BOT_TOKEN"],
            configure_endpoint="/v1/integrations/{provider_key}/connect",
            test_endpoint="/v1/integrations/{connection_id}/test",
            disconnect_endpoint="/v1/integrations/{connection_id}",
            capabilities=[CapabilityManifest(
                key="telegram.message.send", version="1", provider_key="telegram",
                display_name="Send Telegram message", kind="action",
                description="Send a human-approved text message to the specified Telegram chat.",
                input_schema=TelegramMessageInput.model_json_schema(),
                output_schema=TelegramMessageOutput.model_json_schema(),
                required_permissions=["bot can message the target chat"], risk="external_communication",
                timeout_seconds=15, retry_policy=RetryPolicy(max_attempts=1), idempotency="not_safe",
            )],
        )

    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        return test_telegram(secret)

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "telegram.message.send" or not isinstance(payload, TelegramMessageInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        result = send_telegram_message(self._secret(context), payload.chat_id, payload.text)
        return TelegramMessageOutput(
            http_status=result.status_code,
            message_id=result.data["result"]["message_id"],
            duration_ms=result.duration_ms,
        )


class GitHubConnector(EnvironmentConnector):
    settings_attribute = "github_token"
    credential_reference = "env:GEVAX_GITHUB_TOKEN"
    public_setting_attributes = ("repository",)

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        reference, secret, _, _ = super().connection_configuration(settings)
        repository = settings.github_repository
        if not valid_github_repository(repository):
            raise IntegrationFailure("invalid_configuration", "GitHub repository must be owner/repository")
        return reference, secret, {"repository": repository}, repository

    def build_manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_key="github", display_name="GitHub Issues", category="Developer tools",
            description="Read a configured repository and create approved issues.",
            connector_version="1", authentication_method="fine_grained_personal_access_token",
            documentation_url="https://docs.github.com/en/rest/issues/issues",
            connection_setup="local_configuration",
            configuration_variables=["GEVAX_GITHUB_TOKEN", "GEVAX_GITHUB_REPOSITORY"],
            configure_endpoint="/v1/integrations/{provider_key}/connect",
            test_endpoint="/v1/integrations/{connection_id}/test",
            disconnect_endpoint="/v1/integrations/{connection_id}",
            capabilities=[CapabilityManifest(
                key="github.issue.create", version="1", provider_key="github",
                display_name="Create GitHub issue", kind="action",
                description="Create an issue in the configured repository after human approval.",
                input_schema=GitHubIssueInput.model_json_schema(),
                output_schema=GitHubIssueOutput.model_json_schema(),
                required_permissions=["Issues: write"], risk="write", timeout_seconds=20,
                retry_policy=RetryPolicy(max_attempts=1), idempotency="not_safe",
            )],
        )

    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        return test_github(secret, context.connection.config_json.get("repository", ""))

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "github.issue.create" or not isinstance(payload, GitHubIssueInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        secret, config = self._action_context(context)
        result = create_github_issue(
            secret, config["repository"], payload.title, payload.body, context.execution_id or "unknown"
        )
        return GitHubIssueOutput(
            http_status=result.status_code, issue_number=result.data["number"],
            issue_url=result.data["html_url"], duration_ms=result.duration_ms,
        )


class DiscordConnector(EnvironmentConnector):
    settings_attribute = "discord_webhook_url"
    credential_reference = "env:GEVAX_DISCORD_WEBHOOK_URL"

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        values = super().connection_configuration(settings)
        if not valid_discord_webhook(values[1]):
            raise IntegrationFailure("invalid_configuration", "Discord webhook URL is invalid")
        return values

    def build_manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_key="discord", display_name="Discord Webhook", category="Communication",
            description="Post an approved message to a configured Discord channel webhook.",
            connector_version="1", authentication_method="incoming_webhook",
            documentation_url="https://discord.com/developers/docs/resources/webhook",
            connection_setup="local_configuration",
            configuration_variables=["GEVAX_DISCORD_WEBHOOK_URL"],
            configure_endpoint="/v1/integrations/{provider_key}/connect",
            test_endpoint="/v1/integrations/{connection_id}/test",
            disconnect_endpoint="/v1/integrations/{connection_id}",
            capabilities=[CapabilityManifest(
                key="discord.message.send", version="1", provider_key="discord",
                display_name="Send Discord message", kind="action",
                description="Post an approved text message to the configured Discord channel.",
                input_schema=DiscordMessageInput.model_json_schema(),
                output_schema=DiscordMessageOutput.model_json_schema(),
                risk="external_communication", timeout_seconds=15,
                retry_policy=RetryPolicy(max_attempts=1), idempotency="not_safe",
            )],
        )

    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        return test_discord(secret)

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "discord.message.send" or not isinstance(payload, DiscordMessageInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        result = send_discord_message(self._secret(context), payload.text)
        return DiscordMessageOutput(
            http_status=result.status_code, message_id=str(result.data["id"]), duration_ms=result.duration_ms
        )


class NotionConnector(EnvironmentConnector):
    settings_attribute = "notion_token"
    credential_reference = "env:GEVAX_NOTION_TOKEN"
    public_setting_attributes = ("parent_page_id",)

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        reference, secret, _, _ = super().connection_configuration(settings)
        parent_page_id = settings.notion_parent_page_id
        if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", parent_page_id):
            raise IntegrationFailure("invalid_configuration", "Notion parent page ID is invalid")
        return reference, secret, {"parent_page_id": parent_page_id}, "Configured Notion page"

    def build_manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_key="notion", display_name="Notion", category="Productivity",
            description="Create approved pages under a shared Notion parent page.",
            connector_version="1", authentication_method="internal_integration_token",
            documentation_url="https://developers.notion.com/guides/authorization/overview",
            connection_setup="local_configuration",
            configuration_variables=["GEVAX_NOTION_TOKEN", "GEVAX_NOTION_PARENT_PAGE_ID"],
            configure_endpoint="/v1/integrations/{provider_key}/connect",
            test_endpoint="/v1/integrations/{connection_id}/test",
            disconnect_endpoint="/v1/integrations/{connection_id}",
            capabilities=[CapabilityManifest(
                key="notion.page.create", version="1", provider_key="notion",
                display_name="Create Notion page", kind="action",
                description="Create a page beneath the configured parent after human approval.",
                input_schema=NotionPageInput.model_json_schema(),
                output_schema=NotionPageOutput.model_json_schema(),
                required_permissions=["parent page shared with the integration"], risk="write",
                timeout_seconds=20, retry_policy=RetryPolicy(max_attempts=1), idempotency="not_safe",
            )],
        )

    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        return test_notion(secret)

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "notion.page.create" or not isinstance(payload, NotionPageInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        secret, config = self._action_context(context)
        result = create_notion_page(secret, config["parent_page_id"], payload.title, payload.body)
        return NotionPageOutput(
            http_status=result.status_code, page_id=result.data["id"],
            page_url=result.data.get("url", "https://www.notion.so/" + result.data["id"].replace("-", "")),
            duration_ms=result.duration_ms,
        )


class GoogleSheetsConnector(EnvironmentConnector):
    settings_attribute = "google_sheets_service_account_json"
    credential_reference = "env:GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON"
    public_setting_attributes = ("spreadsheet_id",)

    def connection_configuration(self, settings: Settings) -> tuple[str, str, dict[str, Any], str]:
        reference, secret, _, _ = super().connection_configuration(settings)
        spreadsheet_id = settings.google_sheets_spreadsheet_id
        try:
            account = json.loads(secret)
        except (TypeError, ValueError):
            raise IntegrationFailure("invalid_configuration", "Google service-account JSON is invalid") from None
        if (
            not isinstance(account, dict)
            or account.get("type") != "service_account"
            or not isinstance(account.get("client_email"), str)
            or not isinstance(account.get("private_key"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", spreadsheet_id)
        ):
            raise IntegrationFailure("invalid_configuration", "Google Sheets account or spreadsheet configuration is invalid")
        return reference, secret, {"spreadsheet_id": spreadsheet_id}, "Configured spreadsheet"

    def build_manifest(self) -> ProviderManifest:
        return ProviderManifest(
            provider_key="google.sheets", display_name="Google Sheets", category="Productivity",
            description="Append approved rows to one spreadsheet shared with a dedicated service account.",
            connector_version="1", authentication_method="google_service_account",
            documentation_url="https://developers.google.com/workspace/sheets/api",
            connection_setup="local_configuration",
            configuration_variables=["GEVAX_GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", "GEVAX_GOOGLE_SHEETS_SPREADSHEET_ID"],
            configure_endpoint="/v1/integrations/{provider_key}/connect",
            test_endpoint="/v1/integrations/{connection_id}/test",
            disconnect_endpoint="/v1/integrations/{connection_id}",
            capabilities=[CapabilityManifest(
                key="google.sheets.rows.append", version="1", provider_key="google.sheets",
                display_name="Append spreadsheet rows", kind="action",
                description="Append validated literal values to the configured spreadsheet using RAW input mode.",
                input_schema=GoogleSheetsAppendInput.model_json_schema(),
                output_schema=GoogleSheetsAppendOutput.model_json_schema(),
                required_permissions=["Google Sheets API enabled", "target spreadsheet shared with service account"],
                risk="write", timeout_seconds=30, retry_policy=RetryPolicy(max_attempts=1),
                idempotency="not_safe",
            )],
        )

    def _test(self, secret: str, context: ExecutionContext) -> ProviderResult:
        spreadsheet_id = context.connection.config_json.get("spreadsheet_id", "")
        return test_google_sheets(secret, spreadsheet_id)

    def execute(self, capability_key: str, payload: BaseModel, context: ExecutionContext) -> BaseModel:
        if capability_key != "google.sheets.rows.append" or not isinstance(payload, GoogleSheetsAppendInput):
            raise IntegrationFailure("unsupported_capability", "Capability is not supported")
        secret, config = self._action_context(context)
        result = append_google_sheets_rows(secret, config["spreadsheet_id"], payload.range, payload.values)
        return GoogleSheetsAppendOutput(
            http_status=result.status_code,
            updated_range=result.data.get("updatedRange", ""),
            updated_rows=result.data.get("updatedRows", 0),
            duration_ms=result.duration_ms,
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
    for connector, input_type, output_type, capability_key, tool_key in (
        (TelegramConnector(), TelegramMessageInput, TelegramMessageOutput, "telegram.message.send", "telegram.bot"),
        (GitHubConnector(), GitHubIssueInput, GitHubIssueOutput, "github.issue.create", "github.issues"),
        (DiscordConnector(), DiscordMessageInput, DiscordMessageOutput, "discord.message.send", "discord.webhook"),
        (NotionConnector(), NotionPageInput, NotionPageOutput, "notion.page.create", "notion.api"),
        (GoogleSheetsConnector(), GoogleSheetsAppendInput, GoogleSheetsAppendOutput, "google.sheets.rows.append", "google.sheets"),
    ):
        registry.register(
            connector,
            {capability_key: input_type},
            {capability_key: output_type},
            {capability_key: tool_key},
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
            ("jira", "Jira", "Project management", "Issue and project automation.", "https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/"),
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
        raise IntegrationFailure(
            "invalid_provider_response",
            "Integration returned an invalid response",
            outcome_uncertain=capability.manifest.idempotency == "not_safe",
        ) from exc
    return validated.model_dump(mode="json")

