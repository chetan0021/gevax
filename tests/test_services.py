from gevax.services import validate_workflow


def test_validation_rejects_unknown_tool_and_bad_config():
    order, issues = validate_workflow(
        {
            "nodes": [{"key": "x", "kind": "system.shell", "config": {"cmd": "whoami"}}],
            "connections": [],
        }
    )
    assert order == ["x"]
    codes = {issue["code"] for issue in issues}
    assert "unsupported_tool" in codes
    assert "invalid_node_config" in codes
    assert "unknown_node_config" in codes


def test_validation_detects_dangling_and_self_connections():
    order, issues = validate_workflow(
        {
            "nodes": [{"key": "x", "kind": "workspace.task.create", "config": {"title": "t"}}],
            "connections": [{"source": "x", "target": "x"}, {"source": "x", "target": "missing"}],
        }
    )
    assert order == ["x"]
    assert {issue["code"] for issue in issues} >= {"self_connection", "dangling_connection"}


def test_validation_enforces_tool_argument_types_and_database_bounds():
    _, issues = validate_workflow(
        {
            "nodes": [
                {
                    "key": "task",
                    "kind": "workspace.task.create",
                    "config": {"title": "T" * 241, "description": 42},
                }
            ],
            "connections": [],
        }
    )
    assert sum(issue["code"] == "invalid_node_config" for issue in issues) == 2


def test_validation_rejects_empty_and_multiline_conditions():
    _, issues = validate_workflow(
        {
            "nodes": [{"key": "task", "kind": "workspace.task.create", "config": {"title": "Task"}}],
            "connections": [],
            "conditions": ["", "condition one\ncondition two"],
        }
    )
    assert sum(issue["code"] == "invalid_condition" for issue in issues) == 2
