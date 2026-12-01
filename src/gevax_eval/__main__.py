"""Command-line entry point: `python -m gevax_eval`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from gevax.config import Settings
from gevax.evaluation_lab import ROOT, export_evidence_markdown, run_evaluation_milestone
from gevax.integration_framework import DEFAULT_REGISTRY


def _run_offline_checks(check_name: str) -> dict:
    if check_name == "backend":
        from gevax.contracts import ApprovalDecision, WorkflowCreate
        return {"check": "backend", "status": "passed", "detail": f"Contracts loaded ({WorkflowCreate.__name__}, {ApprovalDecision.__name__})"}
    if check_name == "integrations":
        manifests = list(DEFAULT_REGISTRY.catalog_manifests())
        implemented = [m.provider_key for m in manifests if m.implemented]
        catalogue_only = [m.provider_key for m in manifests if not m.implemented]
        return {"check": "integrations", "status": "passed", "implemented": implemented, "catalogue_only": catalogue_only}
    if check_name == "voice-offline":
        from gevax.voice_engine import GeminiLiveGateway
        gw = GeminiLiveGateway("offline-check-key", "gemini-3.8-live")
        static_dir = ROOT / "src" / "gevax" / "static"
        has_pcm = (static_dir / "pcm-capture.js").exists()
        has_blob = (static_dir / "voice-blob.js").exists()
        ok = bool(gw.model == "gemini-3.8-live" and has_pcm and has_blob)
        return {"check": "voice-offline", "status": "passed" if ok else "failed", "model": gw.model, "pcm_capture": has_pcm, "voice_blob": has_blob}
    return {"check": check_name, "status": "unknown"}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="gevax_eval", description="GEVAX Permanent Evaluation Engine (0 Gemini API calls)")
    parser.add_argument("--track", choices=["all", "ps1", "ps2", "ps3"], default="all", help="Target problem statement track")
    parser.add_argument("--check", choices=["backend", "integrations", "voice-offline"], action="append", help="Run targeted offline checks")
    parser.add_argument("--report", action="store_true", help="Write fresh Markdown report to docs/GEVAX_LATEST_EVALUATION_REPORT.md")
    parser.add_argument("--json", action="store_true", help="Output full JSON payload")
    args = parser.parse_args(argv)

    checks_out = [_run_offline_checks(c) for c in (args.check or [])]
    record = run_evaluation_milestone(Settings())

    if args.report:
        report_path = ROOT / "docs" / "GEVAX_LATEST_EVALUATION_REPORT.md"
        report_path.write_text(export_evidence_markdown(record), encoding="utf-8")

    if args.json:
        payload = {"mode": "local_offline_zero_llm_cost", "track": args.track, "checks": checks_out, "evaluation": record}
        if args.track != "all":
            payload["selected_scorecard"] = record["scorecards"][args.track]
        print(json.dumps(payload, indent=2))
    else:
        print("GEVAX Evaluation Engine | Mode: LOCAL OFFLINE (0 Gemini API calls)")
        print(f"Milestone: {record['run_id']} | Commit: {record['git_commit']} | Dataset: {record['dataset_version']}")
        tracks = ["ps1", "ps2", "ps3"] if args.track == "all" else [args.track]
        for t in tracks:
            sc = record["scorecards"][t]
            print(f"  {t.upper()} Internal Avg: {sc['average_measured_pct']}% ({sc['measured_criteria']}/{sc['total_criteria']} criteria measured)")
        print(f"  Failures: {len(record['failures'])} | Skipped (manual/mock/untested): {len(record['skipped'])}")
        for c in checks_out:
            print(f"  Check [{c['check']}]: {c['status']}")
        if args.report:
            print("  Report written: docs/GEVAX_LATEST_EVALUATION_REPORT.md")

    return 1 if record["failures"] or any(c["status"] == "failed" for c in checks_out) else 0


if __name__ == "__main__":
    raise SystemExit(main())
