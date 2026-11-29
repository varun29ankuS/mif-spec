"""Unit tests for mif.mcp_server tools."""

import json
import pytest

mcp = pytest.importorskip("mcp", reason="mcp optional dependency not installed")

from mif.mcp_server import create_server


class TestMcpServer:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.server = create_server()
        self.tools = {t.name: t.fn for t in self.server._tool_manager.list_tools()}

    def test_expected_tools_registered(self):
        expected = {
            "convert_memories",
            "deduplicate_memories",
            "export_memories",
            "import_memories",
            "validate_memories",
            "inspect_memories",
            "list_formats",
        }
        assert expected.issubset(set(self.tools.keys()))

    def test_list_formats(self):
        out = json.loads(self.tools["list_formats"]())
        ids = [f["format_id"] for f in out]
        assert "mif" in ids
        assert "mem0" in ids

    def test_convert_memories_single_step(self):
        mem0_data = json.dumps([
            {"id": "1", "memory": "User prefers dark mode", "created_at": "2026-01-15T10:30:00Z"}
        ])
        md = self.tools["convert_memories"](mem0_data, from_format="mem0", to_format="markdown")
        assert "User prefers dark mode" in md
        assert "---" in md

    def test_deduplicate_memories(self):
        mif_data = json.dumps({
            "mif_version": "2.0",
            "memories": [
                {"id": "11111111-1111-4111-8111-111111111111", "content": "Duplicate", "created_at": "2026-01-15T10:30:00Z"},
                {"id": "22222222-2222-4222-8222-222222222222", "content": "Duplicate", "created_at": "2026-01-15T10:31:00Z"},
                {"id": "33333333-3333-4333-8333-333333333333", "content": "Unique", "created_at": "2026-01-15T10:32:00Z"},
            ],
        })
        res = json.loads(self.tools["deduplicate_memories"](mif_data))
        assert res["memories_kept"] == 2
        assert res["duplicates_removed"] == 1
        assert len(res["document"]["memories"]) == 2

    def test_export_and_import_memories(self):
        mem0_data = json.dumps([
            {"id": "1", "memory": "Likes Rust", "created_at": "2026-01-15T10:30:00Z"}
        ])
        mif_json = self.tools["export_memories"](mem0_data, from_format="mem0")
        parsed = json.loads(mif_json)
        assert parsed["mif_version"] == "2.0"
        assert parsed["memories"][0]["content"] == "Likes Rust"

        generic_json = self.tools["import_memories"](mif_json, to_format="generic")
        items = json.loads(generic_json)
        assert items[0]["content"] == "Likes Rust"

    def test_validate_and_inspect_memories(self):
        mif_data = json.dumps({
            "mif_version": "2.0",
            "memories": [
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "content": "Valid memory",
                    "created_at": "2026-01-15T10:30:00Z",
                    "tags": ["test"],
                }
            ],
        })
        val = json.loads(self.tools["validate_memories"](mif_data))
        assert val["valid"] is True
        assert val["semantic_valid"] is True

        insp = json.loads(self.tools["inspect_memories"](mif_data))
        assert insp["memory_count"] == 1
        assert insp["tags"] == ["test"]
