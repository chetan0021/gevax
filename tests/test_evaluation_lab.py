"""Tests for the GEVAX Permanent Evaluation Engine, CLI, and dev-gated APIs."""

from __future__ import annotations

from dataclasses import replace
import json

from google import genai

from gevax.evaluation_lab import (
    export_evidence_markdown,
    get_milestone_run,
    run_evaluation_milestone,
)
from gevax_eval.__main__ import main as cli_main


def test_normal_evaluation_never_calls_gemini_and_persists_milestones(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("Gemini Client must NOT be called during normal local evaluation")

    monkeypatch.setattr(genai, "Client", fail_if_called)

    first = run_evaluation_milestone()
    second = run_evaluation_milestone()

    assert first["dataset_version"] == "v1.0.0"
    assert second["run_id"] != first["run_id"]
    assert get_milestone_run(first["run_id"]) is not None
    assert get_milestone_run(second["run_id"]) is not None
    assert second["regression_comparison"]["previous_run_id"] == first["run_id"]

    # Failed tests must remain recorded as failures (never hidden)
    failed_ids = {f["test_id"] for f in second["failures"]}
    for r in second["case_results"]:
        if r["test_id"] in failed_ids:
            assert r["status"] == "failed"

    # Mocked & manual voice cases must remain clearly labelled and never faked as automated pass
    mocked = [c for c in second["case_results"] if c["execution_mode"] == "mock_provider"]
    assert len(mocked) >= 1
    assert all(c["status"] == "skipped" for c in mocked)

    # Blocked/approval & workflow safety cases must pass
    wf_cases = {c["test_id"]: c for c in second["case_results"] if c["category"] == "workflow"}
    assert wf_cases["WF-001"]["status"] == "passed"
    assert wf_cases["WF-002"]["status"] == "passed"
    assert wf_cases["WF-003"]["status"] == "passed"
    assert wf_cases["WF-004"]["status"] == "passed"
    assert wf_cases["WF-005"]["status"] == "passed"
    assert wf_cases["WF-006"]["status"] == "passed"
    assert wf_cases["WF-007"]["status"] == "passed"

    md = export_evidence_markdown(second)
    assert "GEVAX Evaluation Scores (Internal)" in md
    assert second["run_id"] in md
    for secret_marker in ["hooks.slack.com", "AQ.Ab8RN6", "postgresql://", "password"]:
        assert secret_marker not in md


def test_cli_eval_ps2_json_and_offline_checks(capsys):
    exit_code = cli_main(["--track", "ps2", "--check", "backend", "--check", "integrations", "--check", "voice-offline", "--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["mode"] == "local_offline_zero_llm_cost"
    assert payload["track"] == "ps2"
    assert len(payload["checks"]) == 3
    assert all(c["status"] == "passed" for c in payload["checks"])
    expected_exit = 1 if payload["evaluation"]["failures"] else 0
    assert exit_code == expected_exit


def test_evaluation_api_endpoints_and_production_gate(client):
    # Production UI must NOT expose Evaluation Lab tab
    html = client.get("/").text
    assert 'id="view-evaluation"' not in html
    assert 'data-view="evaluation"' not in html

    original = client.app.state.settings
    secret = "test-secret-that-is-long-enough-1234"
    try:
        client.app.state.settings = replace(original, environment="development", auth_secret=secret)
        token_res = client.post(
            "/v1/auth/dev-token",
            json={"schema_version": "v1", "email": "member@test.local", "password": "member-password-123"},
        )
        assert token_res.status_code == 200
        headers = {"Authorization": f"Bearer {token_res.json()['access_token']}"}

        ov = client.get("/v1/evaluation/overview", headers=headers)
        assert ov.status_code == 200
        assert ov.json()["dataset_version"] == "v1.0.0"

        run_res = client.post("/v1/evaluation/run", headers=headers)
        assert run_res.status_code == 200
        run_id = run_res.json()["run_id"]

        detail = client.get(f"/v1/evaluation/runs/{run_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["run_id"] == run_id

        exp = client.get(f"/v1/evaluation/export?run_id={run_id}", headers=headers)
        assert exp.status_code == 200
        assert run_id in exp.text

        # In production environment, evaluation APIs must return 404
        client.app.state.settings = replace(
            original,
            environment="production",
            auth_secret=secret,
            single_user_mode=False,
            database_url="postgresql+psycopg://u:p@localhost/db",
        )
        assert client.get("/v1/evaluation/overview", headers=headers).status_code == 404
        assert client.post("/v1/evaluation/run", headers=headers).status_code == 404
    finally:
        client.app.state.settings = original
