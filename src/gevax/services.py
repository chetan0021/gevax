"""Business services independent of HTTP route handlers."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from gevax.contracts import WorkflowCreate, WorkflowInputDefinition, WorkflowUpdate
from gevax.integration_framework import (
    DEFAULT_CREDENTIAL_RESOLVER,
    DEFAULT_REGISTRY,
    ExecutionContext,
    configuration_revision,
    dispatch_capability,
)
from gevax.integrations import IntegrationFailure
from gevax.models import (
    Agent,
    ApprovalRequest,
    AuditEvent,
    Execution,
    ExecutionStep,
    KnowledgeDocument,
    ToolIntegration,
    VoiceSession,
    Workflow,
    WorkflowConnection,
    WorkflowNode,
    WorkflowVersion,
    WorkspaceTask,
)
from gevax.security import Principal


@dataclass
class DomainError(Exception):
    status_code: int
    code: str
    message: str


def audit(
    session: Session,
    principal: Principal,
    action: str,
    resource_type: str,
    resource_id: str | None,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEvent(
            workspace_id=principal.workspace_id,
            actor_id=principal.user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details_json=details or {},
        )
    )


def create_agent(
    session: Session,
    principal: Principal,
    name: str,
    instructions: str,
    config: dict[str, Any] | None = None,
) -> Agent:
    agent = Agent(
        workspace_id=principal.workspace_id,
        name=name,
        instructions=instructions,
        config_json=config or {},
    )
    session.add(agent)
    session.flush()
    audit(session, principal, "agent.created", "agent", agent.id)
    session.commit()
    return agent


def create_voice_session(session: Session, principal: Principal, locale: str) -> VoiceSession:
    voice = VoiceSession(workspace_id=principal.workspace_id, user_id=principal.user_id)
    session.add(voice)
    session.flush()
    audit(
        session, principal, "voice_session.created", "voice_session", voice.id, {"locale": locale}
    )
    session.commit()
    return voice


def add_message(
    session: Session,
    principal: Principal,
    voice_session_id: str,
    role: str,
    text: str,
    metadata: dict[str, Any],
):
    from gevax.models import ConversationMessage

    voice = session.scalar(
        select(VoiceSession).where(
            VoiceSession.id == voice_session_id,
            VoiceSession.workspace_id == principal.workspace_id,
            VoiceSession.user_id == principal.user_id,
        )
    )
    if voice is None:
        raise DomainError(404, "voice_session_not_found", "Voice session not found")
    if voice.status == "ended":
        raise DomainError(409, "voice_session_ended", "Cannot append a message to an ended session")
    row = ConversationMessage(
        workspace_id=principal.workspace_id,
        voice_session_id=voice.id,
        role=role,
        text=text,
        metadata_json=metadata,
        sequence=(
            session.scalar(
                select(func.max(ConversationMessage.sequence)).where(
                    ConversationMessage.voice_session_id == voice.id
                )
            )
            or 0
        )
        + 1,
    )
    session.add(row)
    session.commit()
    return row


def ingest_document(
    session: Session,
    principal: Principal,
    title: str,
    text: str,
    source_uri: str | None,
    *,
    embedder=None,
) -> KnowledgeDocument:
    from gevax.document_intelligence import ExtractedPage
    from gevax.knowledge_service import index_document

    document, _deduplicated = index_document(
        session,
        principal,
        title=title,
        pages=[ExtractedPage(None, text)],
        original_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        source_uri=source_uri,
        embedder=embedder,
    )
    return document


def retrieve_knowledge(
    session: Session, workspace_id: str, query: str, limit: int = 5, *, embedder=None
):
    from gevax.knowledge_service import retrieve_knowledge as retrieve_chunks

    return retrieve_chunks(session, workspace_id, query, limit=limit, embedder=embedder)


def _version_change_summary(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    *,
    revision: int,
    note: str = "",
) -> dict[str, Any]:
    old = previous or {}
    before_nodes = {node.get("key"): node for node in old.get("nodes", [])}
    after_nodes = {node.get("key"): node for node in current.get("nodes", [])}
    before_edges = {str(edge) for edge in old.get("connections", [])}
    after_edges = {str(edge) for edge in current.get("connections", [])}
    fields = (
        "name",
        "description",
        "trigger",
        "inputs",
        "conditions",
        "dependencies",
        "expected_outputs",
        "failure_handling",
        "required_integrations",
        "execution_requirements",
    )
    return {
        "kind": "created" if previous is None else "edited",
        "from_revision": None if previous is None else revision - 1,
        "to_revision": revision,
        "change_note": note.strip()[:500],
        "changed_fields": [field for field in fields if old.get(field) != current.get(field)],
        "nodes_added": sorted(str(key) for key in after_nodes.keys() - before_nodes.keys()),
        "nodes_removed": sorted(str(key) for key in before_nodes.keys() - after_nodes.keys()),
        "nodes_changed": sorted(
            str(key)
            for key in before_nodes.keys() & after_nodes.keys()
            if before_nodes[key] != after_nodes[key]
        ),
        "connections_added": sorted(after_edges - before_edges),
        "connections_removed": sorted(before_edges - after_edges),
    }


def create_workflow(session: Session, principal: Principal, data: WorkflowCreate) -> Workflow:
    if (
        data.agent_id
        and session.scalar(
            select(Agent.id).where(
                Agent.id == data.agent_id, Agent.workspace_id == principal.workspace_id
            )
        )
        is None
    ):
        raise DomainError(404, "agent_not_found", "Agent not found in this workspace")
    definition = data.model_dump(mode="json", exclude={"schema_version", "change_note"})
    definition = _pin_capability_versions(definition)
    validation_order, validation_issues = validate_workflow(definition)
    validation_result = {
        "valid": not validation_issues,
        "issues": validation_issues,
        "execution_order": validation_order,
    }
    keys = [node.key for node in data.nodes]
    edges = [(edge.source, edge.target) for edge in data.connections]
    if len(set(keys)) != len(keys) or len(set(edges)) != len(edges):
        raise DomainError(
            422, "duplicate_graph_entry", "Workflow node keys and connections must be unique"
        )
    known_keys = set(keys)
    if any(
        edge.source not in known_keys or edge.target not in known_keys for edge in data.connections
    ):
        raise DomainError(
            422, "dangling_connection", "Workflow connections must reference existing nodes"
        )
    workflow = Workflow(
        workspace_id=principal.workspace_id,
        owner_id=principal.user_id,
        agent_id=data.agent_id,
        name=data.name,
        description=data.description,
        definition_json=definition,
    )
    session.add(workflow)
    session.flush()
    for node in data.nodes:
        session.add(
            WorkflowNode(
                workspace_id=principal.workspace_id,
                workflow_id=workflow.id,
                node_key=node.key,
                kind=node.kind,
                config_json=node.config,
            )
        )
    session.flush()
    for edge in data.connections:
        session.add(
            WorkflowConnection(
                workspace_id=principal.workspace_id,
                workflow_id=workflow.id,
                source_key=edge.source,
                target_key=edge.target,
                when=edge.when,
            )
        )
    session.add(
        WorkflowVersion(
            workspace_id=principal.workspace_id,
            workflow_id=workflow.id,
            revision=workflow.revision,
            schema_version=workflow.schema_version,
            definition_json=definition,
            validation_json=validation_result,
            changes_json=_version_change_summary(
                None, definition, revision=workflow.revision, note=data.change_note
            ),
            created_by=principal.user_id,
        )
    )
    audit(session, principal, "workflow.created", "workflow", workflow.id)
    session.commit()
    return workflow


def update_workflow(
    session: Session, principal: Principal, workflow_id: str, data: WorkflowUpdate
) -> Workflow:
    workflow = session.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.workspace_id == principal.workspace_id
        )
    )
    if workflow is None:
        raise DomainError(404, "workflow_not_found", "Workflow not found")
    if workflow.revision != data.expected_revision:
        raise DomainError(409, "revision_conflict", "Workflow changed; reload before editing")
    if workflow.status not in {"draft", "denied", "pending_approval", "approved"}:
        raise DomainError(409, "workflow_locked", "Only draft or denied workflows can be edited")
    keys = [node.key for node in data.nodes]
    edges = [(edge.source, edge.target) for edge in data.connections]
    if len(set(keys)) != len(keys) or len(set(edges)) != len(edges):
        raise DomainError(
            422, "duplicate_graph_entry", "Workflow node keys and connections must be unique"
        )
    known_keys = set(keys)
    if any(
        edge.source not in known_keys or edge.target not in known_keys for edge in data.connections
    ):
        raise DomainError(
            422, "dangling_connection", "Workflow connections must reference existing nodes"
        )
    previous_definition = dict(workflow.definition_json or {})
    updated_definition = dict(workflow.definition_json or {})
    updated_definition.update(
        data.model_dump(
            mode="json",
            exclude={"schema_version", "expected_revision", "change_note"},
            exclude_none=True,
        )
    )
    updated_definition = _pin_capability_versions(updated_definition)
    execution_order, validation_issues = validate_workflow(updated_definition)
    validation_result = {
        "valid": not validation_issues,
        "issues": validation_issues,
        "execution_order": execution_order,
    }

    session.execute(
        delete(WorkflowNode).where(
            WorkflowNode.workflow_id == workflow.id,
            WorkflowNode.workspace_id == principal.workspace_id,
        )
    )
    session.execute(
        delete(WorkflowConnection).where(
            WorkflowConnection.workflow_id == workflow.id,
            WorkflowConnection.workspace_id == principal.workspace_id,
        )
    )
    for node in data.nodes:
        session.add(
            WorkflowNode(
                workspace_id=principal.workspace_id,
                workflow_id=workflow.id,
                node_key=node.key,
                kind=node.kind,
                config_json=node.config,
            )
        )
    session.flush()
    for edge in data.connections:
        session.add(
            WorkflowConnection(
                workspace_id=principal.workspace_id,
                workflow_id=workflow.id,
                source_key=edge.source,
                target_key=edge.target,
                when=edge.when,
            )
        )
    workflow.name = data.name
    workflow.description = data.description
    workflow.definition_json = updated_definition
    workflow.agent_id = data.agent_id if data.agent_id is not None else workflow.agent_id
    workflow.status = "draft"
    workflow.revision += 1
    invalidated = session.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.workflow_id == workflow.id,
            ApprovalRequest.workspace_id == principal.workspace_id,
            ApprovalRequest.status.in_(("pending", "approved")),
        )
    )
    for approval in invalidated:
        approval.status = "invalidated"
        approval.reviewed_by = principal.user_id
        approval.reviewed_at = datetime.now(UTC)
        audit(
            session,
            principal,
            "approval.invalidated",
            "approval_request",
            approval.id,
            {"workflow_id": workflow.id, "new_revision": workflow.revision},
        )
    session.add(
        WorkflowVersion(
            workspace_id=principal.workspace_id,
            workflow_id=workflow.id,
            revision=workflow.revision,
            schema_version=workflow.schema_version,
            definition_json=workflow.definition_json,
            validation_json=validation_result,
            changes_json=_version_change_summary(
                previous_definition,
                updated_definition,
                revision=workflow.revision,
                note=data.change_note,
            ),
            created_by=principal.user_id,
        )
    )
    audit(
        session,
        principal,
        "workflow.updated",
        "workflow",
        workflow.id,
        {"revision": workflow.revision},
    )
    session.commit()
    return workflow


def _pin_capability_versions(definition: dict[str, Any]) -> dict[str, Any]:
    """Persist the current registered capability version for legacy/unversioned nodes."""
    pinned = dict(definition)
    nodes = []
    for original in definition.get("nodes", []):
        node = dict(original)
        if node.get("kind") in TOOL_CATALOG and not node.get("capability_version"):
            node["capability_version"] = DEFAULT_REGISTRY.capability(node["kind"]).manifest.version
        nodes.append(node)
    pinned["nodes"] = nodes
    return pinned


TOOL_CATALOG = DEFAULT_REGISTRY.tool_catalog()
INTEGRATION_KEYS = {*DEFAULT_REGISTRY.integration_keys()}


def validate_workflow(definition: dict[str, Any]) -> tuple[list[str], list[dict[str, str]]]:
    nodes = definition.get("nodes", [])
    edges = definition.get("connections", [])
    issues: list[dict[str, str]] = []
    inputs = definition.get("inputs", [])
    conditions = definition.get("conditions", [])
    integrations = definition.get("required_integrations", [])
    if not isinstance(integrations, list) or len(integrations) > 30:
        issues.append(
            {
                "code": "invalid_integrations",
                "message": "Required integrations must be a list of at most 30 tool keys",
            }
        )
        integrations = []
    for integration in integrations:
        if integration not in INTEGRATION_KEYS:
            issues.append(
                {
                    "code": "integration_unavailable",
                    "message": f"Required integration {integration!r} has no registered executable adapter; this workflow is blocked from approval and execution",
                }
            )
    if not isinstance(inputs, list) or len(inputs) > 50:
        issues.append(
            {"code": "invalid_inputs", "message": "Inputs must be a list of at most 50 entries"}
        )
        inputs = []
    if not isinstance(conditions, list) or len(conditions) > 50:
        issues.append(
            {
                "code": "invalid_condition",
                "message": "Conditions must be a list of at most 50 descriptions",
            }
        )
        conditions = []
    for condition in conditions:
        if (
            not isinstance(condition, str)
            or not condition.strip()
            or len(condition) > 500
            or any(char in condition for char in "\r\n\x00")
        ):
            issues.append(
                {
                    "code": "invalid_condition",
                    "message": "Each condition must be one non-empty line of at most 500 characters",
                }
            )
    input_by_name: dict[str, dict[str, Any]] = {}
    for item in inputs:
        try:
            parsed = WorkflowInputDefinition.model_validate(item).model_dump(mode="json")
            if parsed["name"] in input_by_name:
                issues.append(
                    {"code": "duplicate_input", "message": "Workflow input names must be unique"}
                )
            input_by_name[parsed["name"]] = parsed
            if parsed["required"] and parsed["value"] is None:
                issues.append(
                    {
                        "code": "required_input_missing",
                        "message": f"Required input {parsed['name']} needs a value before this workflow can be approved",
                    }
                )
        except (ValidationError, ValueError, TypeError):
            issues.append(
                {
                    "code": "invalid_input",
                    "message": "Workflow inputs must follow the versioned input schema",
                }
            )

    by_key = {n.get("key"): n for n in nodes}
    if len(by_key) != len(nodes):
        issues.append({"code": "duplicate_node_key", "message": "Node keys must be unique"})
    condition_edges: dict[str, set[str]] = {}
    for node in nodes:
        key = node.get("key", "")
        kind = node.get("kind")
        config = node.get("config", {})
        if kind == "workflow.condition":
            if not isinstance(config, dict) or set(config) - {"input", "operator", "value"}:
                issues.append(
                    {
                        "code": "invalid_condition_config",
                        "message": "Condition nodes accept only input, operator, and value",
                        "node_key": key,
                    }
                )
                continue
            input_name = config.get("input")
            operator = config.get("operator")
            input_def = input_by_name.get(input_name) if isinstance(input_name, str) else None
            if (
                input_def is None
                or not input_def.get("value_present", "value" in input_def)
                or input_def.get("value") is None
            ):
                issues.append(
                    {
                        "code": "condition_input_missing",
                        "message": "Condition nodes require a declared input with a configured value",
                        "node_key": key,
                    }
                )
            allowed_operators = {
                "equals",
                "not_equals",
                "contains",
                "greater_than",
                "less_than",
                "is_empty",
                "is_not_empty",
            }
            if operator not in allowed_operators:
                issues.append(
                    {
                        "code": "condition_operator_unsupported",
                        "message": "Condition operator is not supported",
                        "node_key": key,
                    }
                )
            elif operator in {"is_empty", "is_not_empty"}:
                if "value" in config:
                    issues.append(
                        {
                            "code": "invalid_condition_config",
                            "message": "Empty checks do not take a comparison value",
                            "node_key": key,
                        }
                    )
            else:
                if "value" not in config:
                    issues.append(
                        {
                            "code": "condition_value_missing",
                            "message": "Condition comparison value is required",
                            "node_key": key,
                        }
                    )
                elif input_def:
                    expected = config["value"]
                    expected_type = input_def["data_type"]
                    matches = {
                        "string": isinstance(expected, str),
                        "number": isinstance(expected, (int, float))
                        and not isinstance(expected, bool),
                        "integer": isinstance(expected, int) and not isinstance(expected, bool),
                        "boolean": isinstance(expected, bool),
                        "date": isinstance(expected, str),
                        "object": isinstance(expected, dict),
                    }[expected_type]
                    if not matches:
                        issues.append(
                            {
                                "code": "condition_type_mismatch",
                                "message": "Comparison value must match the declared input type",
                                "node_key": key,
                            }
                        )
                if operator == "contains" and input_def and input_def["data_type"] != "string":
                    issues.append(
                        {
                            "code": "condition_type_mismatch",
                            "message": "Contains is supported for string inputs",
                            "node_key": key,
                        }
                    )
                if (
                    operator in {"greater_than", "less_than"}
                    and input_def
                    and input_def["data_type"] not in {"integer", "number"}
                ):
                    issues.append(
                        {
                            "code": "condition_type_mismatch",
                            "message": "Ordering comparisons require a numeric input",
                            "node_key": key,
                        }
                    )
        elif kind not in TOOL_CATALOG:
            issues.append(
                {
                    "code": "unsupported_tool",
                    "message": "Node tool is not allowlisted",
                    "node_key": key,
                }
            )
        elif (
            node.get("capability_version") is not None
            and node.get("capability_version") != DEFAULT_REGISTRY.capability(kind).manifest.version
        ):
            issues.append(
                {
                    "code": "unsupported_capability_version",
                    "message": "Node capability version is not registered",
                    "node_key": key,
                }
            )
        if kind == "workflow.condition":
            continue
        if kind not in TOOL_CATALOG:
            issues.append(
                {
                    "code": "invalid_node_config",
                    "message": "Unsupported tools cannot contain executable configuration",
                    "node_key": key,
                }
            )
            if isinstance(config, dict) and config:
                issues.append(
                    {
                        "code": "unknown_node_config",
                        "message": "Unsupported tools cannot define configuration fields",
                        "node_key": key,
                    }
                )
            continue
        try:
            capability_definition = DEFAULT_REGISTRY.capability(
                kind, node.get("capability_version")
            )
            capability_definition.validate_input(config)
        except IntegrationFailure:
            continue
        except ValidationError as exc:
            allowed_fields = set(DEFAULT_REGISTRY.capability(kind).input_model.model_fields)
            unknown_fields = set(config) - allowed_fields if isinstance(config, dict) else set()
            if unknown_fields:
                issues.append(
                    {
                        "code": "unknown_node_config",
                        "message": "Unknown configuration fields",
                        "node_key": key,
                    }
                )
            for _error in exc.errors():
                issues.append(
                    {
                        "code": "invalid_node_config",
                        "message": "Node configuration does not match the registered capability schema",
                        "node_key": key,
                    }
                )
        except (TypeError, ValueError):
            issues.append(
                {
                    "code": "invalid_node_config",
                    "message": "Node configuration does not match the registered capability schema",
                    "node_key": key,
                }
            )
    adjacency = {key: [] for key in by_key}
    indegree = {key: 0 for key in by_key}
    seen_edges: set[tuple[str, str]] = set()
    for edge in edges:
        source, target, when = edge.get("source"), edge.get("target"), edge.get("when")
        edge_key = (source, target)
        if edge_key in seen_edges:
            issues.append(
                {"code": "duplicate_connection", "message": "Workflow connections must be unique"}
            )
            continue
        seen_edges.add(edge_key)
        if source not in by_key or target not in by_key:
            issues.append(
                {
                    "code": "dangling_connection",
                    "message": "Connections must reference existing nodes",
                }
            )
        elif source == target:
            issues.append(
                {
                    "code": "self_connection",
                    "message": "A node cannot connect to itself",
                    "node_key": source,
                }
            )
        else:
            if by_key[source].get("kind") == "workflow.condition":
                if when not in {"true", "false"}:
                    issues.append(
                        {
                            "code": "condition_branch_missing",
                            "message": "Condition connections must be labeled true or false",
                            "node_key": source,
                        }
                    )
                else:
                    condition_edges.setdefault(source, set()).add(when)
            elif when is not None:
                issues.append(
                    {
                        "code": "unexpected_connection_branch",
                        "message": "Only condition nodes may label a connection",
                        "node_key": source,
                    }
                )
            adjacency[source].append(target)
            indegree[target] += 1
    for key, node in by_key.items():
        if node.get("kind") == "workflow.condition" and condition_edges.get(key, set()) != {
            "true",
            "false",
        }:
            issues.append(
                {
                    "code": "condition_branches_incomplete",
                    "message": "Condition nodes need one true and one false outgoing connection",
                    "node_key": key,
                }
            )
    queue = [key for key, degree in indegree.items() if degree == 0]
    order: list[str] = []
    while queue:
        key = queue.pop(0)
        order.append(key)
        for target in adjacency[key]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if len(order) != len(by_key):
        issues.append(
            {"code": "workflow_cycle", "message": "Workflow connections must form an acyclic graph"}
        )
    return order, issues


def request_approval(
    session: Session, principal: Principal, workflow_id: str, comment: str | None, settings=None
) -> ApprovalRequest:
    workflow = session.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.workspace_id == principal.workspace_id
        )
    )
    if workflow is None:
        raise DomainError(404, "workflow_not_found", "Workflow not found")
    if workflow.status not in {"draft", "denied"}:
        raise DomainError(
            409, "approval_already_pending", "Workflow is already pending or approved"
        )
    order, issues = validate_workflow(workflow.definition_json)
    if issues:
        raise DomainError(422, "workflow_invalid", "; ".join(issue["message"] for issue in issues))
    snapshot = integration_snapshot(
        session, principal.workspace_id, workflow.definition_json, settings
    )
    for key, state in snapshot.items():
        if state.get("status") != "connected":
            raise DomainError(
                422, "integration_not_configured", f"Required integration {key} is not connected"
            )
    workflow.status = "pending_approval"
    version = session.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.workspace_id == principal.workspace_id,
            WorkflowVersion.revision == workflow.revision,
        )
    )
    if version is None:
        order, issues = validate_workflow(workflow.definition_json)
        version = WorkflowVersion(
            workspace_id=principal.workspace_id,
            workflow_id=workflow.id,
            revision=workflow.revision,
            schema_version=workflow.schema_version,
            definition_json=workflow.definition_json,
            validation_json={"valid": not issues, "issues": issues, "execution_order": order},
            changes_json={"kind": "snapshot_backfill", "to_revision": workflow.revision},
            created_by=workflow.owner_id,
        )
        session.add(version)
        session.flush()
    request = ApprovalRequest(
        workspace_id=principal.workspace_id,
        workflow_id=workflow.id,
        workflow_version_id=version.id,
        requested_by=principal.user_id,
        status="pending",
        comment=comment,
        integration_snapshot_json=snapshot,
    )
    session.add(request)
    audit(
        session,
        principal,
        "approval.requested",
        "approval_request",
        request.id,
        {"workflow_id": workflow.id, "execution_order": order},
    )
    session.commit()
    return request


def integration_snapshot(
    session: Session, workspace_id: str, definition: dict, settings=None
) -> dict:
    required = set(definition.get("required_integrations", []))
    actions_by_key: dict[str, list[dict[str, Any]]] = {}
    for node in definition.get("nodes", []):
        kind = node.get("kind")
        try:
            capability = DEFAULT_REGISTRY.capability(kind, node.get("capability_version"))
        except IntegrationFailure:
            continue
        integration_key = capability.integration_key
        if integration_key == "workspace.task.create":
            continue
        required.add(integration_key)
        normalized_input = capability.validate_input(node.get("config", {})).model_dump(mode="json")
        actions_by_key.setdefault(integration_key, []).append(
            {
                "node_key": node.get("key"),
                "capability_key": kind,
                "capability_version": capability.manifest.version,
                "parameters_revision": configuration_revision(normalized_input),
            }
        )
    result: dict[str, Any] = {}
    for key in sorted(required):
        matching = [
            capability
            for capability in DEFAULT_REGISTRY.capabilities()
            if DEFAULT_REGISTRY.capability(capability.key).integration_key == key
        ]
        if not matching or key == "workspace.task.create":
            continue
        provider = DEFAULT_REGISTRY.connector_for(matching[0].provider_key)
        row = session.scalar(
            select(ToolIntegration).where(
                ToolIntegration.workspace_id == workspace_id, ToolIntegration.tool_key == key
            )
        )
        health = provider.check_connection(
            ExecutionContext(
                session=session,
                principal=Principal(user_id="", workspace_id=workspace_id, role="member"),
                settings=settings,
                connection=row,
                credential_resolver=DEFAULT_CREDENTIAL_RESOLVER,
            )
        )
        config = row.config_json if row else {}
        material_config = {key: value for key, value in config.items() if key != "last_tested_at"}
        connector_manifest = provider.manifest
        result[key] = {
            "provider_key": connector_manifest.provider_key,
            "integration_id": row.id if row else None,
            "connection_revision": configuration_revision(
                {
                    "config": material_config,
                    "enabled": row.enabled if row else False,
                    "revision": row.revision if row else 0,
                    "status": row.connection_status if row else "not_configured",
                    "provider_key": row.provider_key if row else None,
                    "external_account_id": row.external_account_id if row else None,
                    "external_account_label": row.external_account_label if row else None,
                }
            ),
            "channel_label": config.get("channel_label", ""),
            "credential_fingerprint": config.get("credential_fingerprint", ""),
            "permission_revision": configuration_revision(
                {
                    "permissions": sorted(row.granted_scopes_json or []) if row else [],
                    "authentication_method": connector_manifest.authentication_method,
                }
            ),
            "connector_version": connector_manifest.connector_version,
            "workspace_policy_revision": "v1",
            "actions": sorted(actions_by_key.get(key, []), key=lambda item: item["node_key"] or ""),
            "status": health.status,
        }
    return result


def decide_approval(
    session: Session,
    principal: Principal,
    approval_id: str,
    decision: str,
    comment: str | None,
    *,
    allow_requester_approval: bool = False,
) -> ApprovalRequest:
    request = session.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workspace_id == principal.workspace_id,
            ApprovalRequest.status == "pending",
        )
    )
    if request is None:
        raise DomainError(404, "approval_not_found", "Pending approval request not found")
    if request.requested_by == principal.user_id and not allow_requester_approval:
        raise DomainError(
            403, "separation_of_duties", "The requester cannot approve their own workflow"
        )
    workflow = session.scalar(
        select(Workflow).where(
            Workflow.id == request.workflow_id, Workflow.workspace_id == principal.workspace_id
        )
    )
    if workflow is None:
        raise DomainError(404, "workflow_not_found", "Workflow not found")
    version = session.get(WorkflowVersion, request.workflow_version_id)
    if decision == "approve" and (
        version is None
        or version.workflow_id != workflow.id
        or version.workspace_id != principal.workspace_id
        or version.revision != workflow.revision
    ):
        request.status = "invalidated"
        request.reviewed_by = principal.user_id
        request.reviewed_at = datetime.now(UTC)
        audit(session, principal, "approval.invalidated", "approval_request", request.id)
        session.commit()
        raise DomainError(
            409,
            "approval_version_changed",
            "The reviewed workflow version changed; request approval again",
        )
    request.status = "approved" if decision == "approve" else "denied"
    request.reviewed_by = principal.user_id
    request.reviewed_at = datetime.now(UTC)
    request.comment = comment or request.comment
    if workflow is not None:
        workflow.status = request.status
    audit(
        session,
        principal,
        f"approval.{request.status}",
        "approval_request",
        request.id,
        {"workflow_id": request.workflow_id},
    )
    session.commit()
    return request


def execute_workflow(
    session: Session, principal: Principal, workflow_id: str, approval_id: str, settings=None
) -> Execution:
    workflow = session.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.workspace_id == principal.workspace_id
        )
    )
    approval = session.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.workflow_id == workflow_id,
            ApprovalRequest.workspace_id == principal.workspace_id,
            ApprovalRequest.status == "approved",
        )
    )
    if workflow is None or approval is None:
        raise DomainError(403, "approval_required", "A valid approved workflow is required")
    if session.scalar(select(Execution.id).where(Execution.approval_id == approval.id)) is not None:
        raise DomainError(
            409, "approval_already_executed", "This approval has already been executed"
        )
    version = (
        session.get(WorkflowVersion, approval.workflow_version_id)
        if approval.workflow_version_id
        else None
    )
    if (
        version is None
        or version.workflow_id != workflow.id
        or version.workspace_id != principal.workspace_id
        or version.revision != workflow.revision
    ):
        raise DomainError(
            409, "workflow_version_missing", "Approved workflow version is unavailable"
        )
    current_snapshot = integration_snapshot(
        session, principal.workspace_id, version.definition_json, settings
    )
    if current_snapshot != (approval.integration_snapshot_json or {}):
        approval.status = "invalidated"
        audit(
            session,
            principal,
            "approval.invalidated.integration_changed",
            "approval_request",
            approval.id,
        )
        session.commit()
        raise DomainError(
            409,
            "approval_integration_changed",
            "Integration settings changed after approval; request a new review",
        )
    order, issues = validate_workflow(version.definition_json)
    if issues:
        raise DomainError(422, "workflow_invalid", "; ".join(issue["message"] for issue in issues))
    node_map = {node["key"]: node for node in version.definition_json["nodes"]}
    input_values = {
        item["name"]: item.get("value") for item in version.definition_json.get("inputs", [])
    }
    outgoing: dict[str, list[dict[str, Any]]] = {key: [] for key in node_map}
    incoming = {key: 0 for key in node_map}
    for edge in version.definition_json.get("connections", []):
        outgoing[edge["source"]].append(edge)
        incoming[edge["target"]] += 1
    active_nodes = {key for key, count in incoming.items() if count == 0}
    execution = Execution(
        workspace_id=principal.workspace_id,
        workflow_id=workflow.id,
        approval_id=approval.id,
        workflow_version_id=version.id,
        started_by=principal.user_id,
        status="running",
        started_at=datetime.now(UTC),
    )
    session.add(execution)
    try:
        session.flush()
        # Commit the execution claim before any workflow action can cause a side effect.
        # UNIQUE(approval_id) then protects against duplicate starts even across requests.
        session.commit()
    except IntegrityError:
        session.rollback()
        raise DomainError(
            409, "approval_already_executed", "This approval has already been executed"
        ) from None
    try:
        for sequence, key in enumerate(order):
            node = node_map[key]
            config = node["config"]
            if key not in active_nodes:
                step_finished_at = datetime.now(UTC)
                session.add(
                    ExecutionStep(
                        workspace_id=principal.workspace_id,
                        execution_id=execution.id,
                        node_key=key,
                        status="skipped",
                        input_json=config,
                        output_json={},
                        error_text="Condition branch was not selected",
                        sequence=sequence,
                        finished_at=step_finished_at,
                    )
                )
                continue
            step_started_at = datetime.now(UTC)
            durable_step = None
            try:
                if node["kind"] == "workflow.condition":
                    actual = input_values[config["input"]]
                    operator = config["operator"]
                    expected = config.get("value")
                    if operator == "equals":
                        condition_result = actual == expected
                    elif operator == "not_equals":
                        condition_result = actual != expected
                    elif operator == "contains":
                        condition_result = expected in actual
                    elif operator == "greater_than":
                        condition_result = actual > expected
                    elif operator == "less_than":
                        condition_result = actual < expected
                    elif operator == "is_empty":
                        condition_result = actual is None or actual == ""
                    else:
                        condition_result = actual is not None and actual != ""
                    step_output = {"result": bool(condition_result)}
                else:
                    capability = DEFAULT_REGISTRY.capability(
                        node["kind"], node.get("capability_version")
                    )
                    integration = None
                    if capability.integration_key != "workspace.task.create":
                        integration = session.scalar(
                            select(ToolIntegration).where(
                                ToolIntegration.workspace_id == principal.workspace_id,
                                ToolIntegration.tool_key == capability.integration_key,
                            )
                        )
                    context = ExecutionContext(
                        session=session,
                        principal=principal,
                        settings=settings,
                        connection=integration,
                        credential_resolver=DEFAULT_CREDENTIAL_RESOLVER,
                        execution_id=execution.id,
                    )
                    durable_step = ExecutionStep(
                        workspace_id=principal.workspace_id,
                        execution_id=execution.id,
                        node_key=key,
                        status="running",
                        input_json=config,
                        output_json={},
                        sequence=sequence,
                        started_at=step_started_at,
                    )
                    session.add(durable_step)
                    # If the process stops after the provider accepts an action, this
                    # committed row remains a reconciliation marker and is never retried.
                    session.commit()
                    step_output = dispatch_capability(
                        node["kind"], config, context, node.get("capability_version")
                    )
                if durable_step is not None:
                    durable_step.status = "succeeded"
                    durable_step.output_json = step_output
                    durable_step.finished_at = datetime.now(UTC)
                else:
                    session.add(ExecutionStep(
                        workspace_id=principal.workspace_id,
                        execution_id=execution.id,
                        node_key=key,
                        status="succeeded",
                        input_json=config,
                        output_json=step_output,
                        sequence=sequence,
                        started_at=step_started_at,
                        finished_at=datetime.now(UTC),
                    ))
                if durable_step is not None:
                    session.commit()
                for edge in outgoing[key]:
                    if (
                        node["kind"] != "workflow.condition"
                        or edge.get("when") == str(condition_result).lower()
                    ):
                        active_nodes.add(edge["target"])
            except (
                SQLAlchemyError,
                ValueError,
                TypeError,
                KeyError,
                IntegrationFailure,
            ) as step_error:
                step_finished_at = datetime.now(UTC)
                if durable_step is not None:
                    durable_step.status = (
                        "outcome_uncertain"
                        if isinstance(step_error, IntegrationFailure)
                        and step_error.outcome_uncertain
                        else "failed"
                    )
                    durable_step.error_text = (
                        step_error.code
                        if isinstance(step_error, IntegrationFailure)
                        else type(step_error).__name__
                    )
                    durable_step.finished_at = step_finished_at
                else:
                    session.add(ExecutionStep(
                        workspace_id=principal.workspace_id,
                        execution_id=execution.id,
                        node_key=key,
                        status=(
                            "outcome_uncertain"
                            if isinstance(step_error, IntegrationFailure)
                            and step_error.outcome_uncertain
                            else "failed"
                        ),
                        input_json=config,
                        output_json={},
                        error_text=(
                            step_error.code
                            if isinstance(step_error, IntegrationFailure)
                            else type(step_error).__name__
                        ),
                        sequence=sequence,
                        started_at=step_started_at,
                        finished_at=step_finished_at,
                    ))
                execution.status = (
                    "outcome_uncertain"
                    if isinstance(step_error, IntegrationFailure) and step_error.outcome_uncertain
                    else "failed"
                )
                execution.error_summary = (
                    f"Step {key} outcome is uncertain; the provider may have accepted the action. "
                    "Check the provider before creating a new approval."
                    if execution.status == "outcome_uncertain"
                    else f"Step {key} failed"
                )
                for skipped_sequence, skipped_key in enumerate(order[sequence + 1 :], sequence + 1):
                    session.add(
                        ExecutionStep(
                            workspace_id=principal.workspace_id,
                            execution_id=execution.id,
                            node_key=skipped_key,
                            status="skipped",
                            input_json={},
                            output_json={},
                            error_text="Prior step failed",
                            sequence=skipped_sequence,
                            finished_at=step_finished_at,
                        )
                    )
                break
        else:
            execution.status = "succeeded"
        execution.finished_at = datetime.now(UTC)
        audit(
            session,
            principal,
            "workflow.executed",
            "execution",
            execution.id,
            {"workflow_id": workflow.id, "status": execution.status, "step_count": len(order)},
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return execution


def list_tasks(session: Session, workspace_id: str):
    return list(
        session.scalars(
            select(WorkspaceTask)
            .where(WorkspaceTask.workspace_id == workspace_id)
            .order_by(WorkspaceTask.created_at.desc())
            .limit(100)
        )
    )


class GeminiLiveGateway:
    """Integration boundary. Real credentialed provider sessions are not wired in this foundation."""

    def __init__(self, api_key: str, model: str):
        self.api_key, self.model = api_key, model

    def ensure_configured(self) -> None:
        if not self.api_key:
            raise DomainError(
                503, "gemini_not_configured", "Gemini Live credentials are not configured"
            )
