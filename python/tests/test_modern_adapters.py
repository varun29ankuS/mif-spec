"""Tests for 2026 modern memory layer adapters: Cognee, Supermemory, Hindsight, PAM."""

import json

from mif import (
    load,
    dump,
    validate,
    CogneeAdapter,
    SupermemoryAdapter,
    HindsightAdapter,
    PamAdapter,
)


class TestCogneeAdapter:
    def test_detect_and_roundtrip_cogx(self):
        cogx = {
            "dataset_name": "main_dataset",
            "version": "1.0",
            "nodes": [
                {
                    "id": "node-1",
                    "labels": ["Entity", "Person"],
                    "properties": {"name": "Alice", "role": "Engineer"},
                },
                {
                    "id": "node-2",
                    "labels": ["Entity", "Company"],
                    "properties": {"name": "Acme Corp"},
                },
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "labels": ["Chunk"],
                    "properties": {"content": "Alice works for Acme Corp", "created_at": "2026-02-01T00:00:00Z"},
                },
            ],
            "edges": [
                {
                    "id": "edge-1",
                    "source": "node-1",
                    "target": "node-2",
                    "type": "WORKS_FOR",
                    "properties": {
                        "semantic_kind": "fact",
                        "valid_from": "2026-01-01T00:00:00Z",
                        "valid_to": None,
                        "confidence": {"score": 0.95, "outcome": "confirmed"},
                        "evidence": [{"role": "derived", "ref": "11111111-1111-4111-8111-111111111111"}],
                    },
                }
            ],
        }
        raw = json.dumps(cogx)
        assert CogneeAdapter().detect(raw) is True

        doc = load(raw)
        assert len(doc.memories) == 1
        assert doc.memories[0].namespace == "main_dataset"
        assert doc.knowledge_graph is not None
        assert len(doc.knowledge_graph.entities) == 3
        assert len(doc.knowledge_graph.relationships) == 1
        rel = doc.knowledge_graph.relationships[0]
        assert rel.confidence == 0.95
        assert rel.source_memory_ids == ["11111111-1111-4111-8111-111111111111"]

        mif_str = dump(doc, format="mif")
        ok, errs = validate(mif_str)
        assert ok, errs

        cogx_out = json.loads(dump(doc, format="cognee"))
        assert cogx_out["dataset_name"] == "main_dataset"
        assert len(cogx_out["edges"]) == 1
        assert cogx_out["edges"][0]["properties"]["evidence"][0]["ref"] == "11111111-1111-4111-8111-111111111111"


class TestSupermemoryAdapter:
    def test_v5_namespace_and_v4_container_tags(self):
        v5_data = json.dumps({
            "namespace": "workspace-alpha",
            "documents": [
                {
                    "id": "doc-1",
                    "content": "Quarterly roadmap notes",
                    "createdAt": "2026-03-01T10:00:00Z",
                    "expiresAt": "2026-12-31T23:59:59Z",
                    "metadata": {"source": "notion"},
                }
            ],
        })
        assert SupermemoryAdapter().detect(v5_data) is True
        doc = load(v5_data)
        assert len(doc.memories) == 1
        assert doc.memories[0].namespace == "workspace-alpha"
        assert doc.memories[0].valid_until is not None

        ok, errs = validate(dump(doc, format="mif"))
        assert ok, errs

        sm_out = json.loads(dump(doc, format="supermemory"))
        assert sm_out["namespace"] == "workspace-alpha"
        assert sm_out["documents"][0]["content"] == "Quarterly roadmap notes"

        # Legacy v3/v4 array with containerTags
        v4_data = json.dumps([
            {"customId": "c1", "content": "Legacy bookmark", "containerTags": ["personal", "web"]}
        ])
        doc4 = load(v4_data)
        assert doc4.memories[0].namespace == "personal"
        assert doc4.memories[0].tags == ["personal", "web"]


class TestHindsightAdapter:
    def test_detect_and_roundtrip_bank(self):
        hs_data = json.dumps({
            "bank_id": "agent-bank-1",
            "items": [
                {
                    "id": "h1",
                    "content": "Alice works at Google as a software engineer",
                    "type": "world",
                    "timestamp": "2026-04-01T08:00:00Z",
                    "trust_level": "high",
                },
                {
                    "id": "h2",
                    "content": "User asked about Rust async runtimes",
                    "type": "experience",
                    "timestamp": "2026-04-02T09:00:00Z",
                    "trust_level": "medium",
                },
            ],
        })
        assert HindsightAdapter().detect(hs_data) is True
        doc = load(hs_data)
        assert len(doc.memories) == 2
        assert doc.memories[0].namespace == "agent-bank-1"
        assert doc.memories[0].memory_type == "learning"
        assert doc.memories[0].source.trust_level == "high"

        ok, errs = validate(dump(doc, format="mif"))
        assert ok, errs

        hs_out = json.loads(dump(doc, format="hindsight"))
        assert hs_out["bank_id"] == "agent-bank-1"
        assert hs_out["items"][0]["type"] == "world"
        assert hs_out["items"][0]["trust_level"] == "high"


class TestPamAdapter:
    def test_detect_and_roundtrip_pam_record(self):
        pam_record = json.dumps({
            "version": "1.0",
            "memory_id": "mem_9f8b2c1a4e7d",
            "timestamp": "2026-11-30T12:00:00Z",
            "type": "semantic_preference",
            "scope": "user_global",
            "content": {
                "subject": "User prefers concise, code-first explanations",
                "confidence": 0.95,
                "decay_factor": 0.01,
            },
            "provenance": {
                "source_agent": "claude-code",
                "source_session": "sess_3810",
                "trust_level": "high",
                "extraction_method": "automatic_synthesis",
            },
        })
        assert PamAdapter().detect(pam_record) is True
        doc = load(pam_record)
        assert len(doc.memories) == 1
        m = doc.memories[0]
        assert m.content == "User prefers concise, code-first explanations"
        assert m.namespace == "user_global"
        assert m.metadata["score"] == 0.95
        assert m.source.agent_name == "claude-code"
        assert m.source.trust_level == "high"

        ok, errs = validate(dump(doc, format="mif"))
        assert ok, errs

        pam_out = json.loads(dump(doc, format="pam"))
        assert len(pam_out["records"]) == 1
        assert pam_out["records"][0]["content"]["subject"] == "User prefers concise, code-first explanations"
        assert pam_out["records"][0]["provenance"]["trust_level"] == "high"
