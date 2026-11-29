from uuid import uuid4

import pytest
from pydantic import ValidationError

from gevax.contracts import (
    ApprovalDecision,
    AuditEventOut,
    ExecutionStepOut,
    ToolIntegrationOut,
    UserOut,
    WorkflowCreate,
    WorkflowUpdate,
    WorkspaceOut,
)


def test_identity_contracts_are_versioned_and_exclude_password_material():
    workspace_id, user_id = uuid4(), uuid4()
    workspace = WorkspaceOut.model_validate({"id": workspace_id, "name": "Demo"})
    user = UserOut.model_validate(
        {
            "id": user_id,
            "workspace_id": workspace_id,
            "email": "demo@example.test",
            "role": "owner",
            "active": True,
        }
    )
    assert workspace.schema_version == user.schema_version == "v1"
    with pytest.raises(ValidationError):
        UserOut.model_validate(
            {
                "id": user_id,
                "workspace_id": workspace_id,
                "email": "demo@example.test",
                "role": "owner",
                "active": True,
                "password_hash": "must-not-cross-api",
            }
        )


def test_workflow_approval_execution_tool_and_audit_contracts():
    workflow = WorkflowCreate.model_validate(
        {
            "name": "Create a task",
            "nodes": [
                {"key": "task", "kind": "workspace.task.create", "config": {"title": "Call back"}}
            ],
            "connections": [],
        }
    )
    edit = WorkflowUpdate.model_validate(
        {
            "expected_revision": 1,
            "name": "Renamed",
            "nodes": workflow.nodes,
            "connections": workflow.connections,
        }
    )
    assert edit.expected_revision == 1
    assert ApprovalDecision.model_validate({"decision": "approve"}).schema_version == "v1"
    assert ExecutionStepOut.model_validate(
        {"node_key": "task", "sequence": 0, "status": "succeeded", "output": {"task_id": str(uuid4())}}
    )
    assert ToolIntegrationOut.model_fields["credential_ref"].default is None
    assert "created_at" in AuditEventOut.model_fields
    with pytest.raises(ValidationError):
        ApprovalDecision.model_validate({"decision": "maybe"})


def test_workflow_typed_input_contract_rejects_invalid_values():
    with pytest.raises(ValidationError):
        WorkflowCreate.model_validate(
            {
                "name": "Bad input",
                "inputs": [{"name": "amount", "data_type": "number", "value": "large"}],
                "nodes": [
                    {"key": "task", "kind": "workspace.task.create", "config": {"title": "Task"}}
                ],
            }
        )

    with pytest.raises(ValidationError):
        WorkflowCreate.model_validate(
            {
                "name": "Bad date",
                "inputs": [{"name": "due_date", "data_type": "date", "value": "next Tuesday"}],
                "nodes": [
                    {"key": "task", "kind": "workspace.task.create", "config": {"title": "Task"}}
                ],
            }
        )
