from __future__ import annotations

from pathlib import Path

from gevax.knowledge_map import (
    KnowledgeMapEdge,
    KnowledgeMapGraph,
    KnowledgeMapNode,
    build_knowledge_map,
)


def test_knowledge_map_deduplicates_nodes_edges_and_drops_invalid_references():
    graph = KnowledgeMapGraph(
        id="kmap_test_1",
        title="Test Map",
        central_topic="Overheating",
        query="Why does machine overheat?",
        nodes=[
            KnowledgeMapNode(
                id="n1", label="Overheating", description="Central", node_type="central_topic"
            ),
            KnowledgeMapNode(
                id="n1", label="Duplicate", description="Ignored", node_type="concept"
            ),
            KnowledgeMapNode(
                id="n2", label="Blocked fan", description="Cause", node_type="cause", source_references=["SOP-MNT-305"]
            ),
        ],
        edges=[
            KnowledgeMapEdge(
                id="e1", source="n1", target="n2", label="causes", relationship_type="causes"
            ),
            KnowledgeMapEdge(
                id="e2", source="n1", target="n2", label="causes", relationship_type="causes"
            ),
            KnowledgeMapEdge(
                id="e3", source="n1", target="missing_node", label="invalid", relationship_type="indicates"
            ),
            KnowledgeMapEdge(
                id="e4", source="n1", target="n1", label="self", relationship_type="depends_on"
            ),
        ],
        created_at="2026-12-03T00:00:00Z",
    )
    assert [n.id for n in graph.nodes] == ["n1", "n2"]
    assert [e.id for e in graph.edges] == ["e1"]


def test_knowledge_map_handles_empty_retrieval_without_fabricating_citations():
    graph = build_knowledge_map("What is the corporate cafeteria Friday pizza menu?", [])
    assert graph.status == "insufficient_evidence"
    assert graph.sources == []
    assert any(n.evidence_status == "unsupported" for n in graph.nodes)
    assert all(not n.source_references for n in graph.nodes)


def test_knowledge_map_api_generates_persists_and_isolates_by_workspace(client):
    sop_bytes = Path("tests/data/sample_sops/05_machine_overheating_maintenance_sop.txt").read_bytes()
    up = client.post(
        "/v1/knowledge/documents/upload",
        headers={
            **client.member_headers,
            "x-file-name": "05_machine_overheating_maintenance_sop.txt",
            "x-document-title": "Machine Thermal Overheating & Maintenance Procedure (SOP-MNT-305)",
        },
        content=sop_bytes,
    )
    assert up.status_code == 201

    gen = client.post(
        "/v1/knowledge/maps/generate",
        headers=client.member_headers,
        json={"query": "Explain why a machine might overheat and show maintenance procedures"},
    )
    assert gen.status_code == 201, gen.text
    payload = gen.json()
    assert payload["status"] == "ready"
    assert any(n["node_type"] == "central_topic" for n in payload["nodes"])
    assert any(n["node_type"] == "source_document" for n in payload["nodes"])
    assert any(e["relationship_type"] == "documented_in" for e in payload["edges"])
    assert payload["sources"]

    listed = client.get("/v1/knowledge/maps", headers=client.member_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == payload["id"]

    other_listed = client.get("/v1/knowledge/maps", headers=client.other_headers)
    assert other_listed.status_code == 200
    assert other_listed.json() == []
