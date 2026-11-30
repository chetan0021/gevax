"""Strict, versioned API contracts shared by the UI and backend."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    schema_version: Literal["v1"] = "v1"


class TokenRequest(Contract):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=256)


class TokenResponse(Contract):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class AgentCreate(Contract):
    name: str = Field(min_length=1, max_length=120)
    instructions: str = Field(default="", max_length=8000)
    config: dict[str, Any] = Field(default_factory=dict, max_length=30)


class AgentOut(Contract):
    id: UUID
    name: str
    instructions: str
    config: dict[str, Any]
    enabled: bool


class VoiceSessionCreate(Contract):
    locale: str = Field(default="en", min_length=2, max_length=24)


class VoiceSessionOut(Contract):
    id: UUID
    status: Literal["created", "active", "ended", "failed"]
    provider: str
    model: str


class MessageCreate(Contract):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=12000)
    metadata: dict[str, Any] = Field(default_factory=dict, max_length=30)


class MessageOut(Contract):
    id: UUID
    voice_session_id: UUID
    role: str
    text: str


class KnowledgeDocumentCreate(Contract):
    title: str = Field(min_length=1, max_length=240)
    content_text: str = Field(min_length=1, max_length=200000)
    source_uri: str | None = Field(default=None, max_length=2048)


class KnowledgeDocumentOut(Contract):
    id: UUID
    title: str
    status: str
    source_uri: str | None
    source_filename: str | None = None
    media_type: str | None = None
    file_size_bytes: int | None = None
    page_count: int | None = None
    ingestion_error: str | None = None
    deduplicated: bool = False


class KnowledgeSourceOut(Contract):
    document_id: UUID
    title: str
    source_uri: str | None = None
    source_filename: str | None = None
    page_number: int | None = None
    chunk_index: int
    reference: str
    score: float = Field(ge=-1, le=1)
    excerpt: str = Field(max_length=1800)


class KnowledgeSearchResponse(Contract):
    query: str
    results: list[KnowledgeSourceOut] = Field(max_length=10)


class WorkflowNodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    kind: str = Field(min_length=1, max_length=80)
    capability_version: str | None = Field(default=None, min_length=1, max_length=32)
    config: dict[str, Any] = Field(default_factory=dict, max_length=30)

    @field_validator("config")
    @classmethod
    def forbid_credential_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        forbidden_names = {
            "api_key", "apikey", "access_token", "refresh_token", "token", "secret",
            "client_secret", "password", "webhook_url", "credential", "credential_ref",
            "authorization", "authorization_header",
        }

        def has_credential_key(item: Any) -> bool:
            if isinstance(item, dict):
                for raw_key, nested in item.items():
                    key = str(raw_key).strip().lower()
                    if (
                        key in forbidden_names
                        or key.endswith(("_token", "_secret", "_password", "_credential"))
                        or has_credential_key(nested)
                    ):
                        return True
            elif isinstance(item, list):
                return any(has_credential_key(nested) for nested in item)
            return False

        if has_credential_key(value):
            raise ValueError("Workflow node configuration cannot include credential fields")
        return value


class WorkflowConnectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    when: Literal["true", "false"] | None = None


class WorkflowTriggerDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    type: Literal["manual", "event", "schedule", "voice"]
    description: str = Field(default="", max_length=500)
    details: dict[str, Any] = Field(default_factory=dict, max_length=20)


class WorkflowInputDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    data_type: Literal["string", "number", "integer", "boolean", "date", "object"]
    description: str = Field(default="", max_length=1000)
    required: bool = False
    value: Any | None = None

    @model_validator(mode="after")
    def check_value_type(self):
        if self.value is None:
            return self
        valid = {
            "string": isinstance(self.value, str),
            "number": isinstance(self.value, (int, float)) and not isinstance(self.value, bool),
            "integer": isinstance(self.value, int) and not isinstance(self.value, bool),
            "boolean": isinstance(self.value, bool),
            "date": isinstance(self.value, str),
            "object": isinstance(self.value, dict),
        }[self.data_type]
        if not valid:
            raise ValueError(f"Input value does not match declared type {self.data_type}")
        if self.data_type == "date":
            try:
                date.fromisoformat(self.value)
            except ValueError:
                raise ValueError("Date inputs must use YYYY-MM-DD format") from None
        return self


class WorkflowCreate(Contract):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    change_note: str = Field(default="", max_length=500)
    agent_id: str | None = None
    trigger: WorkflowTriggerDefinition | None = None
    inputs: list[WorkflowInputDefinition] = Field(default_factory=list, max_length=50)
    conditions: list[str] = Field(default_factory=list, max_length=50)
    dependencies: list[str] = Field(default_factory=list, max_length=50)
    expected_outputs: list[str] = Field(default_factory=list, max_length=50)
    failure_handling: str = Field(default="", max_length=4000)
    required_integrations: list[str] = Field(default_factory=list, max_length=30)
    execution_requirements: list[str] = Field(default_factory=list, max_length=50)
    nodes: list[WorkflowNodeInput] = Field(min_length=1, max_length=100)
    connections: list[WorkflowConnectionInput] = Field(default_factory=list, max_length=300)


class WorkflowOut(Contract):
    id: UUID
    name: str
    description: str
    status: str
    revision: int
    trigger: WorkflowTriggerDefinition | None = None
    inputs: list[WorkflowInputDefinition] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    failure_handling: str = ""
    required_integrations: list[str] = Field(default_factory=list)
    execution_requirements: list[str] = Field(default_factory=list)
    nodes: list[WorkflowNodeInput]
    connections: list[WorkflowConnectionInput]


class GenerationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=12000)


class WorkflowGenerationRequest(Contract):
    source_text: str | None = Field(default=None, max_length=12000)
    voice_session_id: UUID | None = None
    turns: list[GenerationTurn] = Field(default_factory=list, max_length=20)
    agent_id: UUID | None = None
    workflow_id: UUID | None = None
    expected_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_source(self):
        if not self.source_text and not self.voice_session_id and not self.turns:
            raise ValueError("Provide source_text, voice_session_id, or conversation turns")
        if (self.workflow_id is None) != (self.expected_revision is None):
            raise ValueError("workflow_id and expected_revision must be provided together")
        return self


class WorkflowEntity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=1000)
    source_quote: str = Field(min_length=1, max_length=1000)


class WorkflowIntentAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intent: str = Field(min_length=1, max_length=500)
    business_objective: str = Field(min_length=1, max_length=1000)
    entities: list[WorkflowEntity] = Field(default_factory=list, max_length=50)
    parameters: dict[str, Any] = Field(default_factory=dict, max_length=50)
    trigger: WorkflowTriggerDefinition | None = None
    inputs: list[WorkflowInputDefinition] = Field(default_factory=list, max_length=50)
    conditions: list[str] = Field(default_factory=list, max_length=50)
    required_actions: list[str] = Field(default_factory=list, max_length=50)
    dependencies: list[str] = Field(default_factory=list, max_length=50)
    expected_outputs: list[str] = Field(default_factory=list, max_length=50)
    failure_handling: str = Field(default="", max_length=4000)
    required_integrations: list[str] = Field(default_factory=list, max_length=30)
    execution_requirements: list[str] = Field(default_factory=list, max_length=50)
    missing_information: list[str] = Field(default_factory=list, max_length=30)
    ambiguities: list[str] = Field(default_factory=list, max_length=30)
    clarification_question: str | None = Field(default=None, max_length=1200)


class WorkflowVersionOut(Contract):
    id: UUID
    workflow_id: UUID
    revision: int
    workflow_schema_version: str
    definition: dict[str, Any]
    validation: dict[str, Any] = Field(default_factory=dict)
    changes: dict[str, Any] = Field(default_factory=dict)
    created_by: UUID | None
    created_at: datetime


class ValidationIssue(Contract):
    code: str
    message: str
    node_key: str | None = None


class WorkflowValidation(Contract):
    valid: bool
    issues: list[ValidationIssue]
    execution_order: list[str]


class WorkflowGenerationResponse(Contract):
    status: Literal["clarification_needed", "ready"]
    analysis: WorkflowIntentAnalysis
    clarification_question: str | None = None
    validation: WorkflowValidation | None = None
    workflow: WorkflowOut | None = None
    knowledge_sources: list[KnowledgeSourceOut] = Field(default_factory=list, max_length=10)


class ApprovalCreate(Contract):
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalDecision(Contract):
    decision: Literal["approve", "deny"]
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalOut(Contract):
    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID | None = None
    requested_by: UUID | None = None
    status: str
    comment: str | None


class ExecutionStepOut(Contract):
    id: UUID | None = None
    node_key: str = Field(min_length=1, max_length=80)
    sequence: int = Field(ge=0)
    status: Literal[
        "queued", "running", "succeeded", "failed", "skipped", "outcome_uncertain"
    ]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = Field(default=None, max_length=2000)


class ExecutionOut(Contract):
    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID | None = None
    approval_id: UUID | None = None
    status: Literal["queued", "running", "succeeded", "failed", "outcome_uncertain"]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_summary: str | None = None
    steps: list[ExecutionStepOut] = Field(default_factory=list)


class UserOut(Contract):
    id: UUID
    workspace_id: UUID
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Literal["owner", "admin", "member"]
    active: bool


class WorkspaceOut(Contract):
    id: UUID
    name: str = Field(min_length=1, max_length=120)


class WorkflowUpdate(Contract):
    expected_revision: int = Field(ge=1)
    change_note: str = Field(default="", max_length=500)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    agent_id: str | None = None
    trigger: WorkflowTriggerDefinition | None = None
    inputs: list[WorkflowInputDefinition] | None = Field(default=None, max_length=50)
    conditions: list[str] | None = Field(default=None, max_length=50)
    dependencies: list[str] | None = Field(default=None, max_length=50)
    expected_outputs: list[str] | None = Field(default=None, max_length=50)
    failure_handling: str | None = Field(default=None, max_length=4000)
    required_integrations: list[str] | None = Field(default=None, max_length=30)
    execution_requirements: list[str] | None = Field(default=None, max_length=50)
    nodes: list[WorkflowNodeInput] = Field(min_length=1, max_length=100)
    connections: list[WorkflowConnectionInput] = Field(default_factory=list, max_length=300)


class ToolIntegrationOut(Contract):
    id: UUID
    workspace_id: UUID
    tool_key: str
    display_name: str
    enabled: bool
    credential_ref: str | None = None


class SlackConnectRequest(Contract):
    channel_label: str = Field(min_length=1, max_length=100, pattern=r"^[^\r\n\x00]+$")


class IntegrationConnectRequest(Contract):
    """Connect from local environment configuration; credentials are never accepted in API bodies."""


class IntegrationStatusOut(Contract):
    tool_key: str
    display_name: str
    status: Literal[
        "not_configured",
        "configured",
        "connected",
        "credential_changed",
        "disconnected",
        "reauthorization_required",
        "error",
    ]
    channel_label: str | None = None
    last_tested_at: datetime | None = None


class IntegrationCapabilityOut(Contract):
    key: str
    version: str
    provider_key: str
    display_name: str
    kind: Literal["action", "trigger"]
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    required_permissions: list[str] = Field(default_factory=list)
    risk: Literal["read", "write", "destructive", "external_communication"]
    timeout_seconds: int
    retry_policy: dict[str, Any]
    idempotency: Literal["safe", "provider_key", "not_safe"]
    requires_approval: bool = True


class IntegrationProviderOut(Contract):
    provider_key: str
    display_name: str
    category: str
    description: str
    connector_version: str | None = None
    authentication_method: str
    configuration_variables: list[str] = Field(default_factory=list, max_length=20)
    documentation_url: str | None = None
    connection_required: bool
    implemented: bool
    capabilities: list[IntegrationCapabilityOut] = Field(default_factory=list)
    configure_endpoint: str | None = None
    test_endpoint: str | None = None
    disconnect_endpoint: str | None = None


class IntegrationConnectionOut(Contract):
    provider_key: str
    integration_id: UUID | None = None
    display_name: str
    status: Literal[
        "not_configured",
        "configured",
        "connected",
        "credential_changed",
        "disconnected",
        "reauthorization_required",
        "error",
    ]
    authentication_method: str
    channel_label: str | None = None
    last_tested_at: datetime | None = None
    supported_capabilities: list[str] = Field(default_factory=list)


class IntegrationTestOut(Contract):
    status: Literal["ok"]
    provider: str = Field(min_length=1, max_length=80)
    http_status: int
    duration_ms: int


class AuditEventOut(Contract):
    id: UUID
    workspace_id: UUID
    actor_id: UUID | None
    action: str
    resource_type: str
    resource_id: UUID | None
    created_at: datetime


class ToolOut(Contract):
    tool_key: str
    provider_key: str
    integration_key: str
    capability_version: str
    display_name: str
    risk: Literal["read", "write", "destructive", "external_communication"]
    idempotency: Literal["safe", "provider_key", "not_safe"]
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    requires_approval: bool


class TaskOut(Contract):
    id: UUID
    title: str
    description: str
