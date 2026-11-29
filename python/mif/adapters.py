"""Format adapters: convert between external memory formats and MIF v2."""

from __future__ import annotations

import json
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any

from mif.models import (
    MifDocument,
    Memory,
    Source,
    KnowledgeGraph,
    GraphEntity,
    GraphRelationship,
)


class MifAdapter(ABC):
    """Base class for format adapters."""

    @abstractmethod
    def name(self) -> str:
        """Human-readable adapter name."""

    @abstractmethod
    def format_id(self) -> str:
        """Unique format identifier."""

    @abstractmethod
    def detect(self, data: str) -> bool:
        """Return True if this adapter can handle the data."""

    @abstractmethod
    def to_mif(self, data: str) -> MifDocument:
        """Convert external format string to MifDocument."""

    @abstractmethod
    def from_mif(self, doc: MifDocument) -> str:
        """Convert MifDocument to external format string."""


def _parse_datetime(s: str | None) -> str:
    """Parse a datetime string, return ISO format or current time."""
    if not s:
        return datetime.now(timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except (ValueError, AttributeError):
        return datetime.now(timezone.utc).isoformat()


def _ensure_uuid(s: str | None) -> str:
    """Parse UUID string or generate a new one."""
    if s:
        try:
            return str(uuid.UUID(s))
        except ValueError:
            pass
    return str(uuid.uuid4())


def _try_parse_json_list(data: str) -> list[dict[str, Any]] | None:
    """Fast-path parse of a JSON array whose first element is a dict."""
    trimmed = data.lstrip()
    if not trimmed.startswith("["):
        return None
    try:
        parsed = json.loads(trimmed)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        return parsed
    return None


def _try_parse_json_object(data: str) -> dict[str, Any] | None:
    """Fast-path parse of a JSON object."""
    trimmed = data.lstrip()
    if not trimmed.startswith("{"):
        return None
    try:
        parsed = json.loads(trimmed)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(parsed, dict):
        return parsed
    return None


# ---------------------------------------------------------------------------
# MIF v2 native adapter (with Shodh v1/v2 backward-compatible alias)
# ---------------------------------------------------------------------------

class MifJsonAdapter(MifAdapter):
    """Native MIF v2 JSON adapter (also upgrades legacy MIF v1)."""

    def name(self) -> str:
        return "MIF v2 JSON"

    def format_id(self) -> str:
        return "mif"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is None:
            return False
        return "mif_version" in obj or '"shodh-memory"' in data

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        version = parsed.get("mif_version", "")

        if version.startswith("2"):
            return MifDocument.from_dict(parsed)

        if version.startswith("1"):
            return self._convert_v1(parsed)

        # Try as v2 anyway
        return MifDocument.from_dict(parsed)

    def _convert_v1(self, v1: dict) -> MifDocument:
        memories = []
        for m in v1.get("memories", []):
            content = m.get("content", "")
            if not content:
                continue
            raw_id = m.get("id", "")
            mem_id = _strip_prefix_uuid(raw_id, "mem_")
            memory_type = (
                m.get("type") or m.get("memory_type") or "observation"
            ).lower()
            memories.append(Memory(
                id=mem_id,
                content=content,
                memory_type=memory_type,
                created_at=_parse_datetime(m.get("created_at")),
                tags=m.get("tags", []),
            ))
        return MifDocument(
            memories=memories,
            generator={"name": "shodh-memory-v1-import", "version": v1.get("mif_version", "1.0")},
        )

    def from_mif(self, doc: MifDocument) -> str:
        return json.dumps(doc.to_dict(), indent=2, ensure_ascii=False)


class ShodhAdapter(MifJsonAdapter):
    """Backward-compatible alias for MifJsonAdapter (format_id='shodh')."""

    def name(self) -> str:
        return "Shodh Memory (MIF v2/v1)"

    def format_id(self) -> str:
        return "shodh"


def _strip_prefix_uuid(s: str, prefix: str) -> str:
    stripped = s.removeprefix(prefix)
    return _ensure_uuid(stripped)


# ---------------------------------------------------------------------------
# mem0 adapter
# ---------------------------------------------------------------------------

class Mem0Adapter(MifAdapter):
    def name(self) -> str:
        return "mem0"

    def format_id(self) -> str:
        return "mem0"

    def detect(self, data: str) -> bool:
        items = _try_parse_json_list(data)
        if not items:
            return False
        return "memory" in items[0] and "mif_version" not in items[0]

    def to_mif(self, data: str) -> MifDocument:
        items = json.loads(data)
        if not isinstance(items, list):
            raise ValueError("mem0 format requires a JSON array")

        memories = []
        user_id = ""

        for item in items:
            memory_text = item.get("memory", "")
            if not memory_text:
                continue

            mem_id = _ensure_uuid(item.get("id"))

            if not user_id and item.get("user_id"):
                user_id = item["user_id"]

            # Extract metadata
            metadata: dict[str, Any] = {}
            if isinstance(item.get("metadata"), dict):
                for k, v in item["metadata"].items():
                    metadata[k] = v  # preserve original type

            # Map category to memory type
            category = metadata.get("category", "")
            type_map = {
                "preference": "observation",
                "preferences": "observation",
                "decision": "decision",
                "learning": "learning",
                "fact": "learning",
                "error": "error",
                "mistake": "error",
                "task": "task",
                "todo": "task",
            }
            memory_type = type_map.get(category, "observation")

            # Extract tags from metadata (handles both string and list)
            tags = []
            if "tags" in metadata:
                raw_tags = metadata["tags"]
                if isinstance(raw_tags, list):
                    tags = [str(t).strip() for t in raw_tags if str(t).strip()]
                elif isinstance(raw_tags, str):
                    tags = [t.strip() for t in raw_tags.split(",") if t.strip()]

            memories.append(Memory(
                id=mem_id,
                content=memory_text,
                memory_type=memory_type,
                created_at=_parse_datetime(item.get("created_at")),
                tags=tags,
                metadata=metadata,
                source=Source(source_type="mem0"),
                agent_id=item.get("agent_id"),
                user_id=item.get("user_id"),
                external_id=item.get("id"),
            ))

        doc = MifDocument(
            memories=memories,
            generator={"name": "mem0-import", "version": "1.0"},
        )
        if user_id:
            doc.export_meta = {"user_id": user_id}
        return doc

    def from_mif(self, doc: MifDocument) -> str:
        user_id = ""
        if doc.export_meta and isinstance(doc.export_meta, dict):
            user_id = doc.export_meta.get("user_id", "")

        items = []
        for m in doc.memories:
            obj: dict[str, Any] = {
                "id": m.id,
                "memory": m.content,
                "created_at": m.created_at,
                "updated_at": m.updated_at or m.created_at,
            }
            item_user_id = m.user_id or user_id
            if item_user_id:
                obj["user_id"] = item_user_id
            if m.metadata:
                obj["metadata"] = m.metadata
            items.append(obj)
        return json.dumps(items, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Generic JSON adapter
# ---------------------------------------------------------------------------

class GenericJsonAdapter(MifAdapter):
    def name(self) -> str:
        return "Generic JSON"

    def format_id(self) -> str:
        return "generic"

    def detect(self, data: str) -> bool:
        items = _try_parse_json_list(data)
        return bool(items and "content" in items[0])

    def to_mif(self, data: str) -> MifDocument:
        items = json.loads(data)
        if not isinstance(items, list):
            raise ValueError("Generic JSON format requires a JSON array")

        memories = []
        for item in items:
            content = item.get("content", "")
            if not content:
                continue

            mem_id = _ensure_uuid(item.get("id"))

            created_at = _parse_datetime(
                item.get("timestamp") or item.get("created_at") or item.get("date")
            )

            memory_type = (
                item.get("type") or item.get("memory_type") or "observation"
            ).lower()

            tags = []
            if isinstance(item.get("tags"), list):
                tags = [str(t) for t in item["tags"]]

            metadata: dict[str, Any] = {}
            if isinstance(item.get("metadata"), dict):
                for k, v in item["metadata"].items():
                    metadata[k] = v  # preserve original type

            memories.append(Memory(
                id=mem_id,
                content=content,
                memory_type=memory_type,
                created_at=created_at,
                tags=tags,
                metadata=metadata,
                source=Source(source_type="generic_json"),
                external_id=item.get("id"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "generic-json-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        items = []
        for m in doc.memories:
            obj: dict[str, Any] = {
                "id": m.id,
                "content": m.content,
                "type": m.memory_type,
                "timestamp": m.created_at,
            }
            if m.tags:
                obj["tags"] = m.tags
            if m.metadata:
                obj["metadata"] = m.metadata
            items.append(obj)
        return json.dumps(items, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Markdown adapter (YAML frontmatter)
# ---------------------------------------------------------------------------

def _escape_md_separators(text: str) -> str:
    """Escape lines that are exactly ``---`` so they don't break frontmatter parsing."""
    lines = text.split("\n")
    out = []
    for line in lines:
        if line.strip() == "---":
            out.append(line.replace("---", "\\---"))
        else:
            out.append(line)
    return "\n".join(out)


def _unescape_md_separators(text: str) -> str:
    """Reverse the escaping applied by :func:`_escape_md_separators`."""
    return text.replace("\\---", "---")


class MarkdownAdapter(MifAdapter):
    def name(self) -> str:
        return "Markdown (YAML frontmatter)"

    def format_id(self) -> str:
        return "markdown"

    def detect(self, data: str) -> bool:
        return data.lstrip().startswith("---")

    def to_mif(self, data: str) -> MifDocument:
        blocks = _split_frontmatter_blocks(data)
        memories = []

        for frontmatter, body in blocks:
            content = _unescape_md_separators(body.strip())
            if not content:
                continue

            fm = _parse_frontmatter(frontmatter)

            mem_id = _ensure_uuid(fm.get("id"))
            memory_type = fm.get("type", "observation")
            created_at = _parse_datetime(fm.get("created_at") or fm.get("date"))

            # Parse tags: supports [a, b] and a, b
            tags = []
            if "tags" in fm:
                cleaned = fm["tags"].strip().lstrip("[").rstrip("]")
                tags = [
                    t.strip().strip("'\"")
                    for t in cleaned.split(",")
                    if t.strip().strip("'\"")
                ]

            # Remaining frontmatter → metadata
            reserved = {"type", "tags", "created_at", "date", "id"}
            metadata = {k: v for k, v in fm.items() if k not in reserved}

            memories.append(Memory(
                id=mem_id,
                content=content,
                memory_type=memory_type,
                created_at=created_at,
                tags=tags,
                metadata=metadata,
                source=Source(source_type="markdown"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "markdown-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        parts = []
        for m in doc.memories:
            block = "---\n"
            block += f"id: {m.id}\n"
            block += f"type: {m.memory_type}\n"
            block += f"created_at: {m.created_at}\n"
            if m.tags:
                quoted_tags = [f'"{t}"' if "," in t else t for t in m.tags]
                block += f"tags: [{', '.join(quoted_tags)}]\n"
            block += "---\n"
            block += _escape_md_separators(m.content) + "\n"
            parts.append(block)
        return "\n".join(parts)


def _split_frontmatter_blocks(text: str) -> list[tuple[str, str]]:
    """Split markdown into (frontmatter, body) pairs."""
    blocks = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return blocks

    i = 0
    while i < len(lines):
        if lines[i].strip() != "---":
            i += 1
            continue
        i += 1  # skip opening ---

        # Collect frontmatter
        fm_lines = []
        while i < len(lines) and lines[i].strip() != "---":
            fm_lines.append(lines[i])
            i += 1
        if i < len(lines):
            i += 1  # skip closing ---

        # Collect body
        body_lines = []
        while i < len(lines) and lines[i].strip() != "---":
            body_lines.append(lines[i])
            i += 1

        fm = "\n".join(fm_lines)
        body = "\n".join(body_lines)
        if fm or body:
            blocks.append((fm, body))

    return blocks


def _parse_frontmatter(fm: str) -> dict[str, str]:
    """Parse simple YAML frontmatter into key-value pairs."""
    result: dict[str, str] = {}
    for line in fm.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        pos = line.find(":")
        if pos > 0:
            key = line[:pos].strip()
            value = line[pos + 1:].strip()
            if key:
                result[key] = value
    return result


# ---------------------------------------------------------------------------
# CrewAI adapter (LTMSQLiteStorage JSON export)
# ---------------------------------------------------------------------------

class CrewAIAdapter(MifAdapter):
    """Convert CrewAI long-term memory exports to/from MIF.

    CrewAI's LTMSQLiteStorage stores rows with:
      task_description, metadata (JSON string), datetime (Unix timestamp string), score
    """

    def name(self) -> str:
        return "CrewAI"

    def format_id(self) -> str:
        return "crewai"

    def detect(self, data: str) -> bool:
        items = _try_parse_json_list(data)
        return bool(items and "task_description" in items[0])

    def to_mif(self, data: str) -> MifDocument:
        items = json.loads(data)
        if not isinstance(items, list):
            raise ValueError("CrewAI format requires a JSON array")

        memories = []
        for item in items:
            content = item.get("task_description", "")
            if not content:
                continue

            # Parse metadata (may be JSON string or dict)
            raw_meta = item.get("metadata", {})
            if isinstance(raw_meta, str):
                try:
                    metadata = json.loads(raw_meta)
                except (json.JSONDecodeError, TypeError):
                    metadata = {"raw": raw_meta}
            elif isinstance(raw_meta, dict):
                metadata = dict(raw_meta)
            else:
                metadata = {}

            # Parse datetime (Unix timestamp string or ISO)
            raw_dt = item.get("datetime")
            if raw_dt:
                try:
                    ts = float(raw_dt)
                    created_at = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                except (ValueError, TypeError, OSError):
                    created_at = _parse_datetime(str(raw_dt))
            else:
                created_at = _parse_datetime(None)

            # Preserve score in metadata
            score = item.get("score")
            if score is not None:
                metadata["score"] = score

            memories.append(Memory(
                id=_ensure_uuid(None),
                content=content,
                memory_type="observation",
                created_at=created_at,
                metadata=metadata,
                source=Source(source_type="crewai"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "crewai-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        items = []
        for m in doc.memories:
            meta = dict(m.metadata) if m.metadata else {}
            score = meta.pop("score", None)

            obj: dict[str, Any] = {
                "task_description": m.content,
                "metadata": json.dumps(meta, ensure_ascii=False) if meta else "{}",
                "datetime": str(datetime.fromisoformat(
                    m.created_at.replace("Z", "+00:00")
                ).timestamp()),
            }
            if score is not None:
                obj["score"] = score

            items.append(obj)
        return json.dumps(items, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# LangChain / LangMem adapter
# ---------------------------------------------------------------------------

class LangChainAdapter(MifAdapter):
    """Convert LangChain/LangMem memory Item exports to/from MIF.

    LangMem's Item format:
      namespace (list[str]), key, value ({kind, content}),
      created_at, updated_at, score
    """

    def name(self) -> str:
        return "LangChain"

    def format_id(self) -> str:
        return "langchain"

    def detect(self, data: str) -> bool:
        items = _try_parse_json_list(data)
        return bool(items and "namespace" in items[0] and "value" in items[0])

    def to_mif(self, data: str) -> MifDocument:
        items = json.loads(data)
        if not isinstance(items, list):
            raise ValueError("LangChain format requires a JSON array")

        memories = []
        for item in items:
            value = item.get("value", {})
            if isinstance(value, str):
                content = value
            elif isinstance(value, dict):
                content = value.get("content", "")
            else:
                continue

            if not content:
                continue

            # Map kind → memory_type
            kind = ""
            if isinstance(value, dict):
                kind = value.get("kind", "")
            memory_type = kind.lower() if kind else "observation"
            # Normalise known types
            type_map = {
                "memory": "observation",
                "fact": "learning",
                "preference": "observation",
                "note": "observation",
            }
            memory_type = type_map.get(memory_type, memory_type) or "observation"

            # Namespace → tags
            namespace = item.get("namespace", [])
            tags = [str(ns) for ns in namespace] if isinstance(namespace, list) else []

            # Metadata
            metadata: dict[str, Any] = {}
            score = item.get("score")
            if score is not None:
                metadata["score"] = score

            created_at = _parse_datetime(item.get("created_at"))
            updated_at_raw = item.get("updated_at")
            updated_at = _parse_datetime(updated_at_raw) if updated_at_raw else None

            memories.append(Memory(
                id=_ensure_uuid(None),
                content=content,
                memory_type=memory_type,
                created_at=created_at,
                updated_at=updated_at,
                tags=tags,
                metadata=metadata,
                source=Source(source_type="langchain"),
                external_id=item.get("key"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "langchain-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        items = []
        for m in doc.memories:
            meta = dict(m.metadata) if m.metadata else {}
            score = meta.pop("score", None)

            kind = (m.memory_type or "observation").capitalize()

            obj: dict[str, Any] = {
                "namespace": m.tags if m.tags else ["memories"],
                "key": m.external_id or m.id,
                "value": {
                    "kind": kind,
                    "content": m.content,
                },
                "created_at": m.created_at,
            }
            if m.updated_at:
                obj["updated_at"] = m.updated_at
            if score is not None:
                obj["score"] = score

            items.append(obj)
        return json.dumps(items, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Zep / Graphiti adapter (facts, episodes, and temporal knowledge graph)
# ---------------------------------------------------------------------------

class ZepAdapter(MifAdapter):
    """Convert Zep / Graphiti exports to/from MIF v2 (including knowledge graph)."""

    def name(self) -> str:
        return "Zep / Graphiti"

    def format_id(self) -> str:
        return "zep"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is not None:
            if "mif_version" in obj:
                return False
            return any(k in obj for k in ("facts", "edges", "episodes"))
        items = _try_parse_json_list(data)
        if items:
            first = items[0]
            if "fact" in first:
                return True
            if "source_node_uuid" in first and "target_node_uuid" in first:
                return True
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        if isinstance(parsed, list):
            facts = parsed
            episodes: list[dict[str, Any]] = []
            nodes: list[dict[str, Any]] = []
            edges: list[dict[str, Any]] = []
            user_id = None
        elif isinstance(parsed, dict):
            facts = parsed.get("facts", []) or []
            episodes = parsed.get("episodes", []) or []
            nodes = parsed.get("nodes", []) or []
            edges = parsed.get("edges", []) or []
            user_id = parsed.get("user_id")
        else:
            raise ValueError("Zep format requires a JSON object or array")

        memories: list[Memory] = []

        for item in facts:
            if not isinstance(item, dict):
                continue
            content = item.get("fact") or item.get("content") or ""
            if not content:
                continue
            raw_id = item.get("uuid") or item.get("id")
            metadata: dict[str, Any] = {}
            if item.get("rating") is not None:
                metadata["score"] = item["rating"]
            if item.get("name"):
                metadata["relation_type"] = item["name"]

            valid_from = _parse_datetime(item["valid_at"]) if item.get("valid_at") else None
            invalid_raw = item.get("invalid_at") or item.get("expired_at")
            valid_until = _parse_datetime(invalid_raw) if invalid_raw else None

            memories.append(Memory(
                id=_ensure_uuid(raw_id),
                content=content,
                memory_type="learning",
                created_at=_parse_datetime(item.get("created_at")),
                valid_from=valid_from,
                valid_until=valid_until,
                metadata=metadata,
                source=Source(source_type="zep"),
                user_id=item.get("user_id") or user_id,
                external_id=raw_id,
            ))

        for ep in episodes:
            if not isinstance(ep, dict):
                continue
            content = ep.get("content") or ep.get("data") or ""
            if not content:
                continue
            raw_id = ep.get("uuid") or ep.get("id")
            memories.append(Memory(
                id=_ensure_uuid(raw_id),
                content=content,
                memory_type="conversation" if ep.get("role") else "observation",
                created_at=_parse_datetime(ep.get("created_at")),
                source=Source(source_type="zep", session_id=ep.get("session_id")),
                user_id=ep.get("user_id") or user_id,
                external_id=raw_id,
            ))

        kg: KnowledgeGraph | None = None
        if nodes or edges:
            graph_entities = [
                GraphEntity(
                    id=str(n.get("uuid") or n.get("id") or _ensure_uuid(None)),
                    name=str(n.get("name", "")),
                    types=list(n.get("labels", [])) if isinstance(n.get("labels"), list) else [],
                    summary=n.get("summary"),
                    created_at=_parse_datetime(n["created_at"]) if n.get("created_at") else None,
                )
                for n in nodes
                if isinstance(n, dict) and n.get("name")
            ]
            graph_rels = [
                GraphRelationship(
                    id=str(e.get("uuid") or e.get("id") or _ensure_uuid(None)),
                    source_entity_id=str(e["source_node_uuid"]),
                    target_entity_id=str(e["target_node_uuid"]),
                    relation_type=str(e.get("name") or e.get("relation_type") or "relates_to"),
                    context=e.get("fact") or e.get("context"),
                    created_at=_parse_datetime(e["created_at"]) if e.get("created_at") else None,
                    invalidated_at=(
                        _parse_datetime(e.get("invalid_at") or e.get("expired_at"))
                        if (e.get("invalid_at") or e.get("expired_at"))
                        else None
                    ),
                )
                for e in edges
                if isinstance(e, dict) and e.get("source_node_uuid") and e.get("target_node_uuid")
            ]
            if graph_entities or graph_rels:
                kg = KnowledgeGraph(entities=graph_entities, relationships=graph_rels)

        doc = MifDocument(
            memories=memories,
            knowledge_graph=kg,
            generator={"name": "zep-import", "version": "1.0"},
        )
        if user_id:
            doc.export_meta = {"user_id": user_id}
        return doc

    def from_mif(self, doc: MifDocument) -> str:
        facts = []
        for m in doc.memories:
            obj: dict[str, Any] = {
                "uuid": m.external_id or m.id,
                "fact": m.content,
                "created_at": m.created_at,
            }
            if m.valid_from:
                obj["valid_at"] = m.valid_from
            if m.valid_until:
                obj["invalid_at"] = m.valid_until
            if m.metadata and "score" in m.metadata:
                obj["rating"] = m.metadata["score"]
            facts.append(obj)

        out: dict[str, Any] = {"facts": facts}
        if doc.export_meta and doc.export_meta.get("user_id"):
            out["user_id"] = doc.export_meta["user_id"]

        if doc.knowledge_graph:
            out["nodes"] = [
                {
                    "uuid": e.id,
                    "name": e.name,
                    "labels": e.types,
                    **({"summary": e.summary} if e.summary else {}),
                    **({"created_at": e.created_at} if e.created_at else {}),
                }
                for e in doc.knowledge_graph.entities
            ]
            out["edges"] = [
                {
                    "uuid": r.id,
                    "source_node_uuid": r.source_entity_id,
                    "target_node_uuid": r.target_entity_id,
                    "name": r.relation_type,
                    **({"fact": r.context} if r.context else {}),
                    **({"created_at": r.created_at} if r.created_at else {}),
                    **({"invalid_at": r.invalidated_at} if r.invalidated_at else {}),
                }
                for r in doc.knowledge_graph.relationships
            ]

        return json.dumps(out, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Letta (MemGPT) adapter (core memory blocks + archival passages)
# ---------------------------------------------------------------------------

class LettaAdapter(MifAdapter):
    """Convert Letta / MemGPT memory exports (core blocks + archival passages) to/from MIF v2."""

    def name(self) -> str:
        return "Letta (MemGPT)"

    def format_id(self) -> str:
        return "letta"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is not None:
            if "mif_version" in obj:
                return False
            return any(k in obj for k in ("passages", "core_memory", "memory_blocks"))
        items = _try_parse_json_list(data)
        if items:
            first = items[0]
            return "text" in first and any(
                k in first for k in ("embedding_config", "archive_id", "passage_id")
            )
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        if isinstance(parsed, list):
            blocks: list[dict[str, Any]] = []
            passages = parsed
            agent_id = None
        elif isinstance(parsed, dict):
            blocks = parsed.get("memory_blocks") or parsed.get("core_memory") or []
            passages = parsed.get("passages") or []
            agent_id = parsed.get("agent_id")
        else:
            raise ValueError("Letta format requires a JSON object or array")

        memories: list[Memory] = []

        for block in blocks:
            if not isinstance(block, dict):
                continue
            value = block.get("value", "")
            if not value:
                continue
            label = str(block.get("label", "core"))
            metadata: dict[str, Any] = {"block_label": label}
            if block.get("description"):
                metadata["description"] = block["description"]
            if block.get("limit") is not None:
                metadata["limit"] = block["limit"]

            memories.append(Memory(
                id=_ensure_uuid(block.get("id")),
                content=str(value),
                memory_type="context",
                created_at=_parse_datetime(block.get("created_at")),
                tags=["core_memory", label],
                metadata=metadata,
                source=Source(source_type="letta"),
                agent_id=block.get("agent_id") or agent_id,
                external_id=block.get("id"),
            ))

        for p in passages:
            if not isinstance(p, dict):
                continue
            text = p.get("text") or p.get("content") or ""
            if not text:
                continue
            raw_tags = p.get("tags", [])
            tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
            meta = dict(p["metadata"]) if isinstance(p.get("metadata"), dict) else {}

            memories.append(Memory(
                id=_ensure_uuid(p.get("id")),
                content=str(text),
                memory_type="observation",
                created_at=_parse_datetime(p.get("created_at")),
                tags=tags,
                metadata=meta,
                source=Source(source_type="letta"),
                agent_id=p.get("agent_id") or agent_id,
                external_id=p.get("id"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "letta-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        memory_blocks = []
        passages = []

        for m in doc.memories:
            if m.metadata and "block_label" in m.metadata:
                block: dict[str, Any] = {
                    "id": m.external_id or m.id,
                    "label": m.metadata["block_label"],
                    "value": m.content,
                }
                if "description" in m.metadata:
                    block["description"] = m.metadata["description"]
                if "limit" in m.metadata:
                    block["limit"] = m.metadata["limit"]
                memory_blocks.append(block)
            else:
                passage: dict[str, Any] = {
                    "id": m.external_id or m.id,
                    "text": m.content,
                    "created_at": m.created_at,
                }
                if m.tags:
                    passage["tags"] = m.tags
                if m.metadata:
                    passage["metadata"] = m.metadata
                if m.agent_id:
                    passage["agent_id"] = m.agent_id
                passages.append(passage)

        out: dict[str, Any] = {
            "memory_blocks": memory_blocks,
            "passages": passages,
        }
        return json.dumps(out, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Cognee (COGX) adapter (typed graph nodes + edges + evidence)
# ---------------------------------------------------------------------------

class CogneeAdapter(MifAdapter):
    """Convert Cognee COGX JSON graph exports to/from MIF v2."""

    def name(self) -> str:
        return "Cognee (COGX)"

    def format_id(self) -> str:
        return "cognee"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is None or "mif_version" in obj:
            return False
        if "dataset_name" in obj and ("nodes" in obj or "edges" in obj):
            return True
        if "nodes" in obj and "edges" in obj:
            edges = obj.get("edges")
            if isinstance(edges, list) and edges and isinstance(edges[0], dict):
                if "source" in edges[0] and "target" in edges[0]:
                    return True
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        if not isinstance(parsed, dict):
            raise ValueError("Cognee COGX format requires a JSON object")

        dataset = parsed.get("dataset_name")
        nodes = parsed.get("nodes") or []
        edges = parsed.get("edges") or []

        memories: list[Memory] = []
        entities: list[GraphEntity] = []
        relationships: list[GraphRelationship] = []

        for n in nodes:
            if not isinstance(n, dict):
                continue
            nid = str(n.get("id") or _ensure_uuid(None))
            labels = [str(l) for l in n.get("labels", [])] if isinstance(n.get("labels"), list) else []
            props = dict(n.get("properties", {})) if isinstance(n.get("properties"), dict) else {}

            # Text/chunk/memory nodes become MIF memories
            text = props.get("text") or props.get("content")
            if text and any(l.lower() in {"chunk", "document", "memory", "fact"} for l in labels):
                memories.append(Memory(
                    id=_ensure_uuid(nid),
                    content=str(text),
                    memory_type="learning" if "Fact" in labels else "observation",
                    created_at=_parse_datetime(props.get("created_at")),
                    namespace=dataset,
                    tags=[l.lower() for l in labels],
                    metadata={k: v for k, v in props.items() if k not in {"text", "content", "created_at"}},
                    source=Source(source_type="cognee"),
                    external_id=nid,
                ))

            entity_name = str(props.get("name") or props.get("title") or nid)
            attrs = {k: v for k, v in props.items() if k not in {"name", "summary", "created_at"}}
            entities.append(GraphEntity(
                id=nid,
                name=entity_name,
                types=labels,
                attributes=attrs,
                summary=props.get("summary"),
                created_at=_parse_datetime(props["created_at"]) if props.get("created_at") else None,
            ))

        for e in edges:
            if not isinstance(e, dict):
                continue
            src = e.get("source")
            tgt = e.get("target")
            if not src or not tgt:
                continue
            eid = str(e.get("id") or _ensure_uuid(None))
            rel_type = str(e.get("type") or "relates_to")
            props = dict(e.get("properties", {})) if isinstance(e.get("properties"), dict) else {}

            raw_conf = props.get("confidence")
            if isinstance(raw_conf, dict):
                confidence = raw_conf.get("score")
            elif isinstance(raw_conf, (int, float)):
                confidence = float(raw_conf)
            else:
                confidence = None

            evidence = props.get("evidence")
            source_mem_ids: list[str] = []
            if isinstance(evidence, list):
                for ev in evidence:
                    if isinstance(ev, dict) and ev.get("ref"):
                        source_mem_ids.append(str(ev["ref"]))
                    elif isinstance(ev, str):
                        source_mem_ids.append(ev)

            relationships.append(GraphRelationship(
                id=eid,
                source_entity_id=str(src),
                target_entity_id=str(tgt),
                relation_type=rel_type,
                context=props.get("context") or props.get("semantic_kind"),
                confidence=confidence,
                created_at=_parse_datetime(props["valid_from"]) if props.get("valid_from") else None,
                invalidated_at=_parse_datetime(props["valid_to"]) if props.get("valid_to") else None,
                source_memory_ids=source_mem_ids,
            ))

        kg = KnowledgeGraph(entities=entities, relationships=relationships) if (entities or relationships) else None
        doc = MifDocument(
            memories=memories,
            knowledge_graph=kg,
            generator={"name": "cognee-import", "version": str(parsed.get("version", "1.0"))},
        )
        if dataset:
            doc.vendor_extensions["cognee"] = {"dataset_name": dataset}
        return doc

    def from_mif(self, doc: MifDocument) -> str:
        dataset = (
            (doc.vendor_extensions.get("cognee") or {}).get("dataset_name")
            if isinstance(doc.vendor_extensions, dict)
            else None
        ) or (doc.memories[0].namespace if doc.memories and doc.memories[0].namespace else "default")

        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []

        if doc.knowledge_graph:
            for ent in doc.knowledge_graph.entities:
                props: dict[str, Any] = {"name": ent.name, **ent.attributes}
                if ent.summary:
                    props["summary"] = ent.summary
                if ent.created_at:
                    props["created_at"] = ent.created_at
                nodes.append({
                    "id": ent.id,
                    "labels": ent.types or ["Entity"],
                    "properties": props,
                })
            for rel in doc.knowledge_graph.relationships:
                props = {}
                if rel.context:
                    props["semantic_kind"] = rel.context
                if rel.created_at:
                    props["valid_from"] = rel.created_at
                if rel.invalidated_at is not None:
                    props["valid_to"] = rel.invalidated_at
                if rel.confidence is not None:
                    props["confidence"] = {"score": rel.confidence}
                if rel.source_memory_ids:
                    props["evidence"] = [{"role": "derived", "ref": ref} for ref in rel.source_memory_ids]
                edges.append({
                    "id": rel.id,
                    "source": rel.source_entity_id,
                    "target": rel.target_entity_id,
                    "type": rel.relation_type,
                    "properties": props,
                })

        for m in doc.memories:
            nodes.append({
                "id": m.external_id or m.id,
                "labels": ["Memory"],
                "properties": {
                    "content": m.content,
                    "created_at": m.created_at,
                    **m.metadata,
                },
            })

        return json.dumps(
            {"dataset_name": dataset, "version": "1.0", "nodes": nodes, "edges": edges},
            indent=2,
            ensure_ascii=False,
        )


# ---------------------------------------------------------------------------
# Supermemory adapter (v5 namespace + v3/v4 containerTags)
# ---------------------------------------------------------------------------

class SupermemoryAdapter(MifAdapter):
    """Convert Supermemory (v5 namespace & legacy containerTags) exports to/from MIF v2."""

    def name(self) -> str:
        return "Supermemory"

    def format_id(self) -> str:
        return "supermemory"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is not None and "mif_version" not in obj:
            if "documents" in obj and ("namespace" in obj or "containerTags" in obj or "containerTag" in obj):
                return True
            if "memories" in obj and ("namespace" in obj or "containerTags" in obj or "containerTag" in obj):
                return True
        items = _try_parse_json_list(data)
        if items:
            first = items[0]
            if "content" in first and any(k in first for k in ("containerTags", "containerTag", "customId")):
                return True
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        default_ns: str | None = None
        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, dict):
            default_ns = parsed.get("namespace") or parsed.get("containerTag")
            items = parsed.get("documents") or parsed.get("memories") or []
        else:
            raise ValueError("Supermemory format requires a JSON object or array")

        memories: list[Memory] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            content = item.get("content", "")
            if not content:
                continue
            raw_id = item.get("customId") or item.get("id")
            container_tags = item.get("containerTags") or []
            if isinstance(container_tags, str):
                container_tags = [container_tags]
            ns = item.get("namespace") or item.get("containerTag") or default_ns
            if not ns and container_tags:
                ns = str(container_tags[0])
            tags = [str(t) for t in container_tags] if isinstance(container_tags, list) else []

            expires = item.get("expiresAt") or item.get("expires_at")
            valid_until = _parse_datetime(expires) if expires else None
            meta = dict(item["metadata"]) if isinstance(item.get("metadata"), dict) else {}

            memories.append(Memory(
                id=_ensure_uuid(raw_id),
                content=str(content),
                memory_type="observation",
                created_at=_parse_datetime(item.get("createdAt") or item.get("created_at")),
                updated_at=_parse_datetime(item["updatedAt"]) if item.get("updatedAt") else None,
                valid_until=valid_until,
                namespace=ns,
                tags=tags,
                metadata=meta,
                source=Source(source_type="supermemory"),
                external_id=raw_id,
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "supermemory-import", "version": "5.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        ns = next((m.namespace for m in doc.memories if m.namespace), "default")
        documents = []
        for m in doc.memories:
            obj: dict[str, Any] = {
                "id": m.external_id or m.id,
                "content": m.content,
                "createdAt": m.created_at,
            }
            if m.updated_at:
                obj["updatedAt"] = m.updated_at
            if m.valid_until:
                obj["expiresAt"] = m.valid_until
            if m.tags:
                obj["containerTags"] = m.tags
            if m.metadata:
                obj["metadata"] = m.metadata
            documents.append(obj)

        return json.dumps({"namespace": ns, "documents": documents}, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Hindsight (Vectorize) adapter (banks + world/experience/observation items)
# ---------------------------------------------------------------------------

class HindsightAdapter(MifAdapter):
    """Convert Hindsight (Vectorize) bank memory exports to/from MIF v2."""

    def name(self) -> str:
        return "Hindsight"

    def format_id(self) -> str:
        return "hindsight"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is not None and "mif_version" not in obj:
            if "bank_id" in obj and ("items" in obj or "memories" in obj):
                return True
        items = _try_parse_json_list(data)
        if items:
            first = items[0]
            if "bank_id" in first and "content" in first:
                return True
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        default_bank: str | None = None
        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, dict):
            default_bank = parsed.get("bank_id")
            items = parsed.get("items") or parsed.get("memories") or []
        else:
            raise ValueError("Hindsight format requires a JSON object or array")

        type_map = {
            "world": "learning",
            "experience": "observation",
            "observation": "observation",
        }

        memories: list[Memory] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            content = item.get("content", "")
            if not content:
                continue
            raw_type = str(item.get("type") or "observation").lower()
            mem_type = type_map.get(raw_type, raw_type)
            bank_id = item.get("bank_id") or default_bank
            meta = dict(item["metadata"]) if isinstance(item.get("metadata"), dict) else {}
            if raw_type in {"world", "experience"}:
                meta.setdefault("hindsight_type", raw_type)
            if item.get("score") is not None:
                meta["score"] = item["score"]

            memories.append(Memory(
                id=_ensure_uuid(item.get("id")),
                content=str(content),
                memory_type=mem_type,
                created_at=_parse_datetime(item.get("timestamp") or item.get("created_at")),
                namespace=bank_id,
                metadata=meta,
                source=Source(
                    source_type="hindsight",
                    trust_level=item.get("trust_level"),
                ),
                external_id=item.get("id"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "hindsight-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        bank_id = next((m.namespace for m in doc.memories if m.namespace), "default")
        items = []
        for m in doc.memories:
            meta = dict(m.metadata) if m.metadata else {}
            h_type = meta.pop("hindsight_type", None) or (
                "world" if m.memory_type == "learning" else "observation"
            )
            obj: dict[str, Any] = {
                "id": m.external_id or m.id,
                "content": m.content,
                "type": h_type,
                "timestamp": m.created_at,
            }
            if m.source and m.source.trust_level:
                obj["trust_level"] = m.source.trust_level
            if meta:
                obj["metadata"] = meta
            items.append(obj)

        return json.dumps({"bank_id": bank_id, "items": items}, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# PAM (Portable AI Memory) bridge adapter
# ---------------------------------------------------------------------------

class PamAdapter(MifAdapter):
    """Bridge adapter between PAM (Portable AI Memory) JSON and MIF v2."""

    def name(self) -> str:
        return "PAM (Portable AI Memory)"

    def format_id(self) -> str:
        return "pam"

    def detect(self, data: str) -> bool:
        obj = _try_parse_json_object(data)
        if obj is not None and "mif_version" not in obj:
            if "memory_id" in obj and "content" in obj:
                return True
            if "records" in obj and isinstance(obj["records"], list) and obj["records"]:
                first = obj["records"][0]
                if isinstance(first, dict) and "memory_id" in first:
                    return True
        items = _try_parse_json_list(data)
        if items:
            first = items[0]
            if "memory_id" in first and "content" in first:
                return True
        return False

    def to_mif(self, data: str) -> MifDocument:
        parsed = json.loads(data)
        if isinstance(parsed, list):
            records = parsed
        elif isinstance(parsed, dict) and "records" in parsed:
            records = parsed["records"] or []
        elif isinstance(parsed, dict) and "memory_id" in parsed:
            records = [parsed]
        else:
            raise ValueError("PAM format requires a PAM record object or array of records")

        memories: list[Memory] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            raw_content = rec.get("content")
            meta: dict[str, Any] = {}
            if isinstance(raw_content, dict):
                content = str(raw_content.get("subject") or raw_content.get("text") or "")
                if raw_content.get("confidence") is not None:
                    meta["score"] = raw_content["confidence"]
                if raw_content.get("decay_factor") is not None:
                    meta["decay_factor"] = raw_content["decay_factor"]
            else:
                content = str(raw_content or "")
            if not content:
                continue

            prov = rec.get("provenance") if isinstance(rec.get("provenance"), dict) else {}
            src = Source(
                source_type="pam",
                session_id=prov.get("source_session"),
                agent_name=prov.get("source_agent"),
                trust_level=prov.get("trust_level"),
            )
            if prov.get("extraction_method"):
                meta["extraction_method"] = prov["extraction_method"]

            related: list[str] = []
            if isinstance(rec.get("relations"), list):
                for rel in rec["relations"]:
                    if isinstance(rel, dict) and rel.get("target_memory_id"):
                        related.append(str(rel["target_memory_id"]))

            memories.append(Memory(
                id=_ensure_uuid(rec.get("memory_id")),
                content=content,
                memory_type=str(rec.get("type") or "observation"),
                created_at=_parse_datetime(rec.get("timestamp")),
                namespace=rec.get("scope"),
                metadata=meta,
                source=src,
                related_memory_ids=related,
                external_id=rec.get("memory_id"),
            ))

        return MifDocument(
            memories=memories,
            generator={"name": "pam-import", "version": "1.0"},
        )

    def from_mif(self, doc: MifDocument) -> str:
        records = []
        for m in doc.memories:
            content_obj: dict[str, Any] = {"subject": m.content}
            if m.metadata and "score" in m.metadata:
                content_obj["confidence"] = m.metadata["score"]
            if m.metadata and "decay_factor" in m.metadata:
                content_obj["decay_factor"] = m.metadata["decay_factor"]

            rec: dict[str, Any] = {
                "version": "1.0",
                "memory_id": m.external_id or m.id,
                "timestamp": m.created_at,
                "type": m.memory_type or "observation",
                "content": content_obj,
            }
            if m.namespace:
                rec["scope"] = m.namespace
            if m.source:
                prov: dict[str, Any] = {}
                if m.source.agent_name:
                    prov["source_agent"] = m.source.agent_name
                if m.source.session_id:
                    prov["source_session"] = m.source.session_id
                if m.source.trust_level:
                    prov["trust_level"] = m.source.trust_level
                if prov:
                    rec["provenance"] = prov
            if m.related_memory_ids:
                rec["relations"] = [
                    {"target_memory_id": rid, "relation_type": "related"}
                    for rid in m.related_memory_ids
                ]
            records.append(rec)

        return json.dumps({"version": "1.0", "records": records}, indent=2, ensure_ascii=False)
