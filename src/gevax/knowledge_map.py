"""Evidence-grounded Knowledge Map builder and strict graph validator for Live Knowledge Mapping."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

KnowledgeNodeType = Literal[
    "central_topic",
    "concept",
    "cause",
    "symptom",
    "procedure",
    "recommendation",
    "supporting_evidence",
    "source_document",
    "warning",
]

KnowledgeEdgeType = Literal[
    "causes",
    "contributes_to",
    "indicates",
    "requires",
    "prevents",
    "depends_on",
    "documented_in",
    "supported_by",
]

EvidenceStatus = Literal["verified", "inferred", "unsupported"]


class KnowledgeMapNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=140)
    description: str = Field(min_length=1, max_length=1200)
    node_type: KnowledgeNodeType
    source_references: list[str] = Field(default_factory=list, max_length=20)
    evidence_status: EvidenceStatus = "verified"
    parent_id: str | None = Field(default=None, max_length=80)
    display_metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeMapEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)
    relationship_type: KnowledgeEdgeType
    evidence_references: list[str] = Field(default_factory=list, max_length=20)
    validation_status: EvidenceStatus = "verified"


class KnowledgeMapGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["v1"] = "v1"
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    central_topic: str = Field(min_length=1, max_length=160)
    query: str = Field(min_length=1, max_length=500)
    status: Literal["ready", "insufficient_evidence", "partial"] = "ready"
    nodes: list[KnowledgeMapNode] = Field(default_factory=list, max_length=80)
    edges: list[KnowledgeMapEdge] = Field(default_factory=list, max_length=160)
    sources: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    created_at: str

    @model_validator(mode="after")
    def validate_graph_integrity(self) -> KnowledgeMapGraph:
        seen_nodes: set[str] = set()
        deduped_nodes: list[KnowledgeMapNode] = []
        for node in self.nodes:
            if node.id in seen_nodes:
                continue
            seen_nodes.add(node.id)
            deduped_nodes.append(node)
        self.nodes = deduped_nodes

        seen_edges: set[str] = set()
        seen_pairs: set[tuple[str, str, str]] = set()
        valid_edges: list[KnowledgeMapEdge] = []
        for edge in self.edges:
            if edge.source not in seen_nodes or edge.target not in seen_nodes:
                continue
            if edge.source == edge.target:
                continue
            pair_key = (edge.source, edge.target, edge.relationship_type)
            if edge.id in seen_edges or pair_key in seen_pairs:
                continue
            seen_edges.add(edge.id)
            seen_pairs.add(pair_key)
            valid_edges.append(edge)
        self.edges = valid_edges
        return self


def _slug_id(prefix: str, text: str) -> str:
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    clean = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:24] or "node"
    return f"{prefix}_{clean}_{digest}"


def _classify_sentence(line: str) -> tuple[KnowledgeNodeType, KnowledgeEdgeType, str]:
    lower = line.lower()
    if any(w in lower for w in ("never", "emergency", "shutdown", "danger", "warning", "do not", "exceeds", "> 95", "> 85", "> 70", "> 7.1")):
        return "warning", "indicates", "warns / threshold"
    if any(w in lower for w in ("cause", "overheat", "blockage", "leak", "abnormal", "knocking", "drips", "recurring", "repeat")):
        return "cause", "causes", "cause / trigger"
    if any(w in lower for w in ("symptom", "temperature", "pressure", "vibration", "alarm", "sight-glass")):
        return "symptom", "indicates", "indicates"
    if any(w in lower for w in ("step ", "inspect", "verify", "shut down", "reduce", "check", "isolate", "tag ", "create ", "inform ", "escalate", "log ")):
        return "procedure", "requires", "requires step"
    if any(w in lower for w in ("recommend", "should", "must", "postponed", "assemble")):
        return "recommendation", "requires", "recommends"
    return "concept", "supported_by", "relates to"


def _extract_clauses(content: str) -> list[str]:
    # Split numbered/bulleted lines and sentences cleanly while preserving meaningful length.
    raw_lines = re.split(r"(?:\r?\n|(?:\s+(?=\d+\.\s|[a-d]\)\s|Section\s+\d+|-\s)))", content)
    clauses: list[str] = []
    for raw in raw_lines:
        clean = re.sub(r"\s+", " ", raw).strip(" -•\t")
        if len(clean) < 18:
            continue
        if clean.startswith("[SYNTHETIC") or clean.startswith("Title:") or clean.startswith("Applies to:"):
            continue
        clauses.append(clean[:260])
    return clauses


def _short_label(clause: str) -> str:
    stripped = re.sub(r"^(?:Section\s+\d+\s*[—-]\s*|\d+\.\s*|[a-d]\)\s*|Step\s+\d+:\s*)", "", clause, flags=re.IGNORECASE)
    words = stripped.split()
    label = " ".join(words[:6]).rstrip(".,;:")
    return label[:64] if label else stripped[:48]


def _keywords(text: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9\u0900-\u097F]{3,}", text.lower())
    stop = {"the", "and", "for", "with", "that", "this", "from", "are", "into", "when", "until"}
    return list(dict.fromkeys(t for t in tokens if t not in stop))[:8]


def build_knowledge_map(query: str, hits: list[dict[str, Any]]) -> KnowledgeMapGraph:
    """Build a strictly grounded KnowledgeMapGraph from retrieved workspace passages."""
    clean_query = (query or "").strip()[:500] or "Workspace Knowledge Map"
    now_iso = datetime.now(UTC).isoformat()
    map_id = f"kmap_{uuid.uuid4().hex[:12]}"

    central_label = clean_query[:72].rstrip("?.!")
    central_id = "central_topic"

    if not hits:
        nodes = [
            KnowledgeMapNode(
                id=central_id,
                label=central_label,
                description=f"Requested knowledge map for: {clean_query}",
                node_type="central_topic",
                source_references=[],
                evidence_status="unsupported",
                display_metadata={"stage": 0, "keywords": _keywords(clean_query)},
            ),
            KnowledgeMapNode(
                id="unsupported_notice",
                label="Insufficient Workspace Evidence",
                description="No grounded workspace document passages met the relevance threshold for this query.",
                node_type="warning",
                source_references=[],
                evidence_status="unsupported",
                parent_id=central_id,
                display_metadata={"stage": 1, "keywords": ["insufficient", "evidence"]},
            ),
        ]
        edges = [
            KnowledgeMapEdge(
                id="edge_central_unsupported",
                source=central_id,
                target="unsupported_notice",
                label="unsupported",
                relationship_type="supported_by",
                evidence_references=[],
                validation_status="unsupported",
            )
        ]
        return KnowledgeMapGraph(
            id=map_id,
            title=f"Knowledge Map: {central_label}",
            central_topic=central_label,
            query=clean_query,
            status="insufficient_evidence",
            nodes=nodes,
            edges=edges,
            sources=[],
            created_at=now_iso,
        )

    nodes: list[KnowledgeMapNode] = [
        KnowledgeMapNode(
            id=central_id,
            label=central_label,
            description=f"Evidence-grounded explanation map synthesized from {len(hits)} retrieved workspace passage(s).",
            node_type="central_topic",
            source_references=[str(h.get("reference") or h.get("title") or "") for h in hits if h.get("reference") or h.get("title")],
            evidence_status="verified",
            display_metadata={"stage": 0, "keywords": _keywords(clean_query)},
        )
    ]
    edges: list[KnowledgeMapEdge] = []
    source_summaries: list[dict[str, Any]] = []
    seen_labels: set[str] = {central_label.lower()}
    source_node_ids: dict[str, str] = {}

    for hit_idx, hit in enumerate(hits[:4]):
        ref = str(hit.get("reference") or hit.get("title") or f"Source {hit_idx + 1}").strip()
        title = str(hit.get("title") or ref).strip()
        content = str(hit.get("content") or hit.get("excerpt") or "").strip()
        score = hit.get("score")

        src_key = ref.lower()
        if src_key not in source_node_ids:
            src_id = _slug_id("src", ref)
            source_node_ids[src_key] = src_id
            nodes.append(
                KnowledgeMapNode(
                    id=src_id,
                    label=title[:64],
                    description=f"Source reference: {ref}" + (f" (similarity {round(float(score), 3)})" if score is not None else ""),
                    node_type="source_document",
                    source_references=[ref],
                    evidence_status="verified",
                    parent_id=central_id,
                    display_metadata={"stage": 3, "reference": ref, "score": score, "keywords": _keywords(title)},
                )
            )
            source_summaries.append({"title": title, "reference": ref, "score": score})
        else:
            src_id = source_node_ids[src_key]

        clauses = _extract_clauses(content)[:4]
        prev_procedure_id: str | None = None
        for c_idx, clause in enumerate(clauses):
            label = _short_label(clause)
            if label.lower() in seen_labels:
                continue
            seen_labels.add(label.lower())
            node_type, rel_type, rel_label = _classify_sentence(clause)
            node_id = _slug_id(node_type[:4], f"{hit_idx}_{c_idx}_{label}")
            stage = 1 if c_idx == 0 else 2
            parent_id = prev_procedure_id if (node_type == "procedure" and prev_procedure_id) else central_id

            nodes.append(
                KnowledgeMapNode(
                    id=node_id,
                    label=label,
                    description=clause,
                    node_type=node_type,
                    source_references=[ref],
                    evidence_status="verified",
                    parent_id=parent_id,
                    display_metadata={"stage": stage, "keywords": _keywords(clause)},
                )
            )
            edges.append(
                KnowledgeMapEdge(
                    id=_slug_id("e", f"{parent_id}_{node_id}"),
                    source=parent_id,
                    target=node_id,
                    label=rel_label,
                    relationship_type=rel_type,
                    evidence_references=[ref],
                    validation_status="verified",
                )
            )
            edges.append(
                KnowledgeMapEdge(
                    id=_slug_id("esrc", f"{node_id}_{src_id}"),
                    source=node_id,
                    target=src_id,
                    label="documented in",
                    relationship_type="documented_in",
                    evidence_references=[ref],
                    validation_status="verified",
                )
            )
            if node_type == "procedure":
                prev_procedure_id = node_id

    return KnowledgeMapGraph(
        id=map_id,
        title=f"Knowledge Map: {central_label}",
        central_topic=central_label,
        query=clean_query,
        status="ready",
        nodes=nodes,
        edges=edges,
        sources=source_summaries,
        created_at=now_iso,
    )
