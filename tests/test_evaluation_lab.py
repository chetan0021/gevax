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


def test_kb_hinglish_normalization_abstention_and_missing_model_error(monkeypatch):
    from gevax.embeddings import EmbeddingError, FastEmbedder
    from gevax.knowledge_service import MIN_COSINE_SCORE, normalize_multilingual_query
    from gevax.evaluation_lab import BENCHMARK_PASSAGES, _cosine

    # 1. Hinglish query normalizes cleanly and retrieves leave policy >= MIN_COSINE_SCORE
    norm = normalize_multilingual_query("Chhutti lene ke liye kaunsa form aur kitne din pehle dena hota hai?")
    assert "छुट्टी" in norm and "leave" in norm
    embedder = FastEmbedder()
    q_vec = embedder.embed([norm])[0]
    leave_vec = embedder.embed([BENCHMARK_PASSAGES["leave"]])[0]
    assert _cosine(q_vec, leave_vec) >= MIN_COSINE_SCORE

    # 2. Adversarial out-of-domain query stays below MIN_COSINE_SCORE (safe abstention)
    adv_vec = embedder.embed(["What is our company policy on Mars rover reimbursement and quantum coffee?"])[0]
    for passage in BENCHMARK_PASSAGES.values():
        p_vec = embedder.embed([passage])[0]
        assert _cosine(adv_vec, p_vec) < MIN_COSINE_SCORE

    # 3. Missing/unavailable embedding model raises EmbeddingError (never silent fallback)
    def broken_load():
        raise EmbeddingError("The local embedding model could not be loaded.")

    monkeypatch.setattr("gevax.embeddings._load_model", broken_load)
    try:
        embedder.embed(["test"])
        raise AssertionError("Expected EmbeddingError when model cannot load")
    except EmbeddingError:
        pass


def test_ps1_ps2_ps3_flagship_hinglish_equipment_scenario():
    import hashlib
    from gevax.contracts import WorkflowCreate
    from gevax.document_intelligence import ExtractedPage
    from gevax.embeddings import FastEmbedder
    from gevax.evaluation_lab import _make_isolated_session
    from gevax.knowledge_service import index_document, retrieve_knowledge
    from gevax.services import create_workflow, decide_approval, execute_workflow, list_tasks, request_approval

    db, requester, approver = _make_isolated_session()
    try:
        embedder = FastEmbedder()
        # PS1: Index English Equipment SOP
        sop_text = (
            "Equipment Fault SOP: If a compressor or industrial pump malfunctions, "
            "shut off the main power valve immediately, log an urgent maintenance task, "
            "and notify the operations supervisor."
        )
        doc, _created = index_document(
            db,
            requester,
            title="Equipment Maintenance SOP",
            pages=[ExtractedPage(page_number=1, text=sop_text)],
            original_hash=hashlib.sha256(sop_text.encode("utf-8")).hexdigest(),
            source_filename="equipment_sop.txt",
            media_type="text/plain",
            file_size_bytes=len(sop_text.encode("utf-8")),
            page_count=1,
            embedder=embedder,
        )
        assert doc.status == "ready"

        # PS1 + PS3: Frontline employee asks in Hinglish
        hits = retrieve_knowledge(
            db,
            requester.workspace_id,
            "Agar upkaran kharab ho jaye toh suraksha SOP kya hai?",
            embedder=embedder,
        )
        assert len(hits) >= 1
        assert hits[0].document_id == doc.id

        # PS2: Create workflow -> request approval -> approve (separate user) -> execute -> verify task persistence
        wf = create_workflow(
            db,
            requester,
            WorkflowCreate(
                name="Equipment Fault Escalation",
                description="Log maintenance task grounded in Equipment SOP",
                trigger={"type": "voice", "description": "Hinglish frontline fault report"},
                inputs=[],
                nodes=[
                    {
                        "key": "log_fault",
                        "kind": "workspace.task.create",
                        "config": {
                            "title": "Compressor Fault Inspection",
                            "description": f"Grounded in {hits[0].reference}",
                        },
                    }
                ],
                connections=[],
                expected_outputs=["Maintenance task created"],
            ),
        )
        app = request_approval(db, requester, wf.id, "Frontline escalation")
        decide_approval(db, approver, app.id, "approve", "Approved by supervisor")
        ex = execute_workflow(db, requester, wf.id, app.id)
        assert ex.status == "succeeded"

        persisted_tasks = list_tasks(db, requester.workspace_id)
        assert any(t.title == "Compressor Fault Inspection" for t in persisted_tasks)
    finally:
        db.close()
