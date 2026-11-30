"""Run a small, real local embedding benchmark for English/Indic retrieval."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

from gevax.embeddings import FastEmbedder
from gevax.knowledge_service import MIN_COSINE_SCORE

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


PASSAGES = {
    "banking": "Staff must receive manager approval before updating bank account details in payroll.",
    "safety": "During a fire evacuation, employees should use the east exit and gather outside at the marked assembly point.",
    "leave": "Employees request paid leave by submitting the leave form to their supervisor five business days in advance.",
}


def cosine(left: list[float], right: list[float]) -> float:
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def main() -> int:
    cases = json.loads((ROOT / "tests" / "data" / "knowledge_retrieval_evaluation.json").read_text(encoding="utf-8"))
    model = FastEmbedder()
    document_keys = list(PASSAGES)
    document_vectors = model.embed([PASSAGES[key] for key in document_keys])
    timings: list[float] = []
    results = []
    for case in cases:
        started = perf_counter()
        query_vector = model.embed([case["query"]])[0]
        timings.append((perf_counter() - started) * 1000)
        scores = [cosine(query_vector, vector) for vector in document_vectors]
        best_index = max(range(len(scores)), key=scores.__getitem__)
        best_document = document_keys[best_index]
        best_score = scores[best_index]
        retrieved_document = best_document if best_score >= MIN_COSINE_SCORE else None
        results.append((case, best_document, best_score, retrieved_document))
        print(
            f"{case['id']}: expected={case['expected_document']} "
            f"retrieved={retrieved_document or 'ABSTAIN'} score={best_score:.3f}"
        )

    top_one_correct = sum(best == case["expected_document"] for case, best, _score, _retrieved in results)
    returned = [item for item in results if item[3] is not None]
    correct_returned = sum(retrieved == case["expected_document"] for case, _best, _score, retrieved in returned)
    wrong_returned = len(returned) - correct_returned
    ordered = sorted(timings)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    print(
        f"model={model.model_name} dimensions={model.dimensions} "
        f"top1={top_one_correct}/{len(cases)} ({top_one_correct / len(cases):.1%}) "
        f"threshold={MIN_COSINE_SCORE:.2f} returned={len(returned)}/{len(cases)} "
        f"correct_returned={correct_returned} wrong_returned={wrong_returned} "
        f"abstained={len(cases) - len(returned)} "
        f"precision_when_returned={correct_returned / len(returned):.1%} "
        f"embedding_ms_median={median(timings):.2f} embedding_ms_p95={ordered[p95_index]:.2f}"
    )
    return 0 if wrong_returned == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
