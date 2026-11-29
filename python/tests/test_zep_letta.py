"""Tests for ZepAdapter, LettaAdapter, and Phase 1-3 enhancements."""

import json
import pytest

from mif import (
    load,
    dump,
    convert,
    validate,
    ZepAdapter,
    LettaAdapter,
    EntityReference,
    Embedding,
    Source,
    Memory,
)


class TestZepAdapter:
    def test_detect_and_roundtrip_with_graph(self):
        zep_export = {
            "user_id": "user-42",
            "facts": [
                {
                    "uuid": "11111111-1111-4111-8111-111111111111",
                    "fact": "User works on Rust distributed systems",
                    "created_at": "2026-01-10T10:00:00Z",
                    "valid_at": "2026-01-01T00:00:00Z",
                    "invalid_at": "2026-06-01T00:00:00Z",
                    "rating": 0.92,
                }
            ],
            "episodes": [
                {
                    "uuid": "22222222-2222-4222-8222-222222222222",
                    "content": "Discussed RocksDB tuning",
                    "role": "user",
                    "session_id": "sess-1",
                    "created_at": "2026-01-11T12:00:00Z",
                }
            ],
            "nodes": [
                {"uuid": "e1", "name": "Rust", "labels": ["technology"], "summary": "Systems language"},
                {"uuid": "e2", "name": "RocksDB", "labels": ["technology"]},
            ],
            "edges": [
                {
                    "uuid": "r1",
                    "source_node_uuid": "e1",
                    "target_node_uuid": "e2",
                    "name": "pairs_with",
                    "fact": "Used together in storage engine",
                    "created_at": "2026-01-10T10:00:00Z",
                    "invalid_at": "2026-05-01T00:00:00Z",
                }
            ],
        }
        raw = json.dumps(zep_export)
        adapter = ZepAdapter()
        assert adapter.detect(raw) is True

        # Auto-detect via load()
        doc = load(raw)
        assert len(doc.memories) == 2
        assert doc.memories[0].content == "User works on Rust distributed systems"
        assert doc.memories[0].valid_from is not None
        assert doc.memories[0].valid_until is not None
        assert doc.memories[0].metadata["score"] == 0.92
        assert doc.memories[0].user_id == "user-42"
        assert doc.memories[1].memory_type == "conversation"
        assert doc.knowledge_graph is not None
        assert len(doc.knowledge_graph.entities) == 2
        assert len(doc.knowledge_graph.relationships) == 1
        assert doc.knowledge_graph.relationships[0].invalidated_at is not None

        # Valid MIF v2 JSON
        mif_str = dump(doc, format="mif")
        ok, errs = validate(mif_str)
        assert ok, errs

        # Round-trip back to Zep
        zep_out = json.loads(dump(doc, format="zep"))
        assert len(zep_out["facts"]) == 2
        assert len(zep_out["nodes"]) == 2
        assert len(zep_out["edges"]) == 1
        assert zep_out["edges"][0]["invalid_at"] is not None

    def test_detect_fact_array(self):
        raw = json.dumps([{"uuid": "f1", "fact": "Prefers vim", "created_at": "2026-01-01T00:00:00Z"}])
        doc = load(raw)
        assert len(doc.memories) == 1
        assert doc.memories[0].content == "Prefers vim"


class TestLettaAdapter:
    def test_detect_and_roundtrip_blocks_and_passages(self):
        letta_export = {
            "agent_id": "agent-letta-1",
            "memory_blocks": [
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "label": "human",
                    "value": "Name: Varun. Prefers concise answers.",
                    "description": "User profile",
                    "limit": 2000,
                }
            ],
            "passages": [
                {
                    "id": "22222222-2222-4222-8222-222222222222",
                    "text": "Migrated database to RocksDB in February 2026",
                    "created_at": "2026-02-10T09:00:00Z",
                    "tags": ["infra"],
                }
            ],
        }
        raw = json.dumps(letta_export)
        adapter = LettaAdapter()
        assert adapter.detect(raw) is True

        doc = load(raw)
        assert len(doc.memories) == 2
        assert doc.memories[0].memory_type == "context"
        assert doc.memories[0].metadata["block_label"] == "human"
        assert doc.memories[0].agent_id == "agent-letta-1"
        assert doc.memories[1].content == "Migrated database to RocksDB in February 2026"
        assert doc.memories[1].tags == ["infra"]

        mif_str = dump(doc, format="mif")
        ok, errs = validate(mif_str)
        assert ok, errs

        letta_out = json.loads(dump(doc, format="letta"))
        assert len(letta_out["memory_blocks"]) == 1
        assert letta_out["memory_blocks"][0]["label"] == "human"
        assert len(letta_out["passages"]) == 1
        assert letta_out["passages"][0]["text"] == "Migrated database to RocksDB in February 2026"


class TestHardeningAndParity:
    def test_generic_json_mentioning_memory_not_misdetected_as_mem0(self):
        raw = json.dumps([
            {"content": 'Increase "memory" limit to 4GB', "timestamp": "2026-01-15T10:00:00Z"}
        ])
        doc = load(raw)
        assert doc.memories[0].source.source_type == "generic_json"

    def test_mem0_preserves_multi_user_ids(self):
        raw = json.dumps([
            {"id": "1", "memory": "Alice likes tea", "user_id": "alice", "created_at": "2026-01-01T00:00:00Z"},
            {"id": "2", "memory": "Bob likes coffee", "user_id": "bob", "created_at": "2026-01-01T00:00:00Z"},
        ])
        doc = load(raw, format="mem0")
        assert doc.memories[0].user_id == "alice"
        assert doc.memories[1].user_id == "bob"
        rt = json.loads(dump(doc, format="mem0"))
        assert rt[0]["user_id"] == "alice"
        assert rt[1]["user_id"] == "bob"

    def test_nested_models_preserve_extra_fields(self):
        ent = EntityReference.from_dict({"name": "Rust", "entity_type": "technology", "wikidata_id": "Q123"})
        assert ent.to_dict()["wikidata_id"] == "Q123"

        emb = Embedding.from_dict({"model": "m", "dimensions": 2, "vector": [0.1, 0.2], "quantized": True})
        assert emb.to_dict()["quantized"] is True

        src = Source.from_dict({"source_type": "user", "channel": "cli"})
        assert src.to_dict()["channel"] == "cli"

    def test_langchain_metadata_is_dict_not_none(self):
        raw = json.dumps([
            {"namespace": ["u1"], "key": "k1", "value": {"kind": "Memory", "content": "hi"}, "created_at": "2026-01-01T00:00:00Z"}
        ])
        doc = load(raw, format="langchain")
        assert isinstance(doc.memories[0].metadata, dict)
