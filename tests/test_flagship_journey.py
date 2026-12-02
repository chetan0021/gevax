from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from gevax.integrations import SlackResult
from gevax.models import User, Workspace, WorkspaceTask
from gevax.voice_api import _search_workspace_history


def test_flagship_machine_overheating_ps1_ps2_ps3_end_to_end(client, monkeypatch):
    # 1. PS1: Upload synthetic Machine 3 Overheating SOP and verify EN/HI/Hinglish + abstention
    sop_bytes = Path("tests/data/sample_sops/05_machine_overheating_maintenance_sop.txt").read_bytes()
    upload = client.post(
        "/v1/knowledge/documents/upload",
        headers={
            **client.member_headers,
            "x-file-name": "05_machine_overheating_maintenance_sop.txt",
            "x-document-title": "Machine Thermal Overheating & Maintenance Procedure (SOP-MNT-305)",
        },
        content=sop_bytes,
    )
    assert upload.status_code == 201
    assert upload.json()["status"] == "ready"

    for q in [
        "Machine three is overheating again check maintenance procedure",
        "मशीन 3 गर्म हो रही है मेंटेनेंस प्रोसीजर बताओ",
        "Machine 3 overheating maintenance procedure",
    ]:
        sr = client.get(f"/v1/knowledge/search?q={quote(q)}", headers=client.member_headers)
        assert sr.status_code == 200
        results = sr.json()["results"]
        assert results, f"Expected SOP hit for {q}"
        assert "SOP-MNT-305" in results[0]["title"]

    unrelated = client.get(
        f"/v1/knowledge/search?q={quote('What is the corporate cafeteria Friday pizza menu?')}",
        headers=client.member_headers,
    )
    assert unrelated.status_code == 200
    assert unrelated.json()["results"] == []

    # 2. Persistent Workspace History: prior incident lookup + workspace isolation
    with client.app.state.SessionLocal() as db:
        ws = db.query(Workspace).first()
        member = db.query(User).filter(User.role == "member").first()
        ws_id = ws.id
        member_id = member.id
        other_ws = Workspace(name="Isolated Other Plant")
        db.add(other_ws)
        db.flush()
        db.add(
            WorkspaceTask(
                workspace_id=ws_id,
                created_by=member_id,
                title="Machine 3 thermal warning last week",
                description="Cooling fan intake cleared and coolant valve V-301 inspected.",
            )
        )
        db.add(
            WorkspaceTask(
                workspace_id=other_ws.id,
                created_by=member_id,
                title="Machine 3 secret other workspace incident",
                description="Must never leak across workspaces.",
            )
        )
        db.commit()

    history = _search_workspace_history(
        client.app.state.SessionLocal, ws_id, "Machine 3 overheating last week"
    )
    assert len(history["tasks"]) == 1
    assert "last week" in history["tasks"][0]["title"]
    assert all("other workspace" not in t["title"] for t in history["tasks"])

    # 3. PS2: Multi-step workflow (create maintenance task -> notify supervisor on Slack)
    sent_slack: list[str] = []

    def fake_slack(webhook_url: str, message: str, timeout_seconds: int) -> SlackResult:
        sent_slack.append(message)
        return SlackResult(status_code=200, duration_ms=12)

    from dataclasses import replace

    from gevax.integration_framework import integration_registry

    monkeypatch.setattr("gevax.integrations.send_slack_message", fake_slack)
    client.app.state.provider_registry = integration_registry(slack_sender=fake_slack)
    client.app.state.settings = replace(
        client.app.state.settings,
        slack_webhook_url="https://hooks.slack.com/services/T000/B000/TESTFLAGSHIP",
    )
    conn = client.post(
        "/v1/integrations/slack/connect",
        headers=client.owner_headers,
        json={"schema_version": "v1", "channel_label": "#ops-alerts"},
    )
    assert conn.status_code == 200, conn.text
    test_conn = client.post("/v1/integrations/slack/test", headers=client.owner_headers)
    assert test_conn.status_code == 200, test_conn.text
    sent_slack.clear()

    wf = client.post(
        "/v1/workflows",
        headers=client.member_headers,
        json={
            "schema_version": "v1",
            "name": "Machine 3 Overheating Response",
            "description": "Create maintenance task and inform shift supervisor",
            "trigger": {"type": "manual", "description": "Voice flagship incident"},
            "expected_outputs": ["Maintenance task persisted", "Supervisor notified"],
            "nodes": [
                {
                    "key": "create_maint_task",
                    "kind": "workspace.task.create",
                    "config": {
                        "title": "Inspect Machine 3 overheating (recurring)",
                        "description": "Follow SOP-MNT-305: check coolant valve V-301 and fan intake.",
                    },
                },
                {
                    "key": "notify_supervisor",
                    "kind": "slack.message.send",
                    "config": {
                        "text": "Machine 3 overheating again (repeat from last week). Maintenance task created."
                    },
                },
            ],
            "connections": [{"source": "create_maint_task", "target": "notify_supervisor"}],
        },
    )
    assert wf.status_code == 201
    wf_id = wf.json()["id"]

    # Request approval & enforce separation of duties
    req = client.post(
        f"/v1/workflows/{wf_id}/approvals",
        headers=client.member_headers,
        json={"schema_version": "v1", "comment": "Machine 3 overheating recurring incident"},
    )
    assert req.status_code == 201, req.text
    app_id = req.json()["id"]

    self_approve = client.post(
        f"/v1/approvals/{app_id}/decision",
        headers=client.member_headers,
        json={"schema_version": "v1", "decision": "approve", "comment": "self"},
    )
    assert self_approve.status_code == 403

    approved = client.post(
        f"/v1/approvals/{app_id}/decision",
        headers=client.owner_headers,
        json={"schema_version": "v1", "decision": "approve", "comment": "Approved by supervisor"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Execute with approved approval_id and verify duplicate replay protection
    exec1 = client.post(
        f"/v1/workflows/{wf_id}/executions?approval_id={app_id}",
        headers=client.member_headers,
    )
    assert exec1.status_code == 201, exec1.text
    assert exec1.json()["status"] == "succeeded"
    assert len(exec1.json()["steps"]) == 2
    assert len(sent_slack) == 1

    exec2 = client.post(
        f"/v1/workflows/{wf_id}/executions?approval_id={app_id}",
        headers=client.member_headers,
    )
    assert exec2.status_code in {200, 409}
    assert len(sent_slack) == 1  # No duplicate Slack notification

    # 4. PS3: Frontline case creation & escalation
    case = client.post(
        "/v1/cases",
        headers=client.member_headers,
        json={
            "customer_ref": "Plant-B Line 3",
            "title": "Machine 3 recurring thermal alarm",
            "priority": "P1",
            "summary": "Temperature reached 91C; repeat incident from last week.",
        },
    )
    assert case.status_code == 201
    case_id = case.json()["id"]
    assert case.json()["status"] == "open"

    escalated = client.post(
        f"/v1/cases/{case_id}/escalate",
        headers=client.member_headers,
        json={"escalation_note": "Supervisor handoff requested per SOP-MNT-305", "notify_slack": False},
    )
    assert escalated.status_code == 200
    assert escalated.json()["status"] == "escalated"
    assert escalated.json()["notification_status"] == "not_requested"
