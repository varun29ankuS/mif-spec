/** Format adapters: convert between external memory formats and MIF v2. */

import { randomUUID } from "crypto";
import { MifDocument, Memory, Source, KnowledgeGraph, GraphEntity, GraphRelationship } from "./models";

// ---------------------------------------------------------------------------
// Adapter interface
// ---------------------------------------------------------------------------

export interface MifAdapter {
  name(): string;
  formatId(): string;
  detect(data: string): boolean;
  toMif(data: string): MifDocument;
  fromMif(doc: MifDocument): string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function ensureUuid(s?: string | null): string {
  if (s && UUID_RE.test(s)) return s;
  return randomUUID();
}

function parseDate(s?: string | null): string {
  if (!s) return new Date().toISOString();
  try {
    const d = new Date(s);
    if (!isNaN(d.getTime())) return d.toISOString();
  } catch {}
  return new Date().toISOString();
}

function tryParseJsonList(data: string): Record<string, unknown>[] | null {
  const t = data.trimStart();
  if (!t.startsWith("[")) return null;
  try {
    const parsed = JSON.parse(t);
    if (Array.isArray(parsed) && parsed.length > 0 && parsed[0] && typeof parsed[0] === "object" && !Array.isArray(parsed[0])) {
      return parsed;
    }
  } catch {}
  return null;
}

function tryParseJsonObject(data: string): Record<string, unknown> | null {
  const t = data.trimStart();
  if (!t.startsWith("{")) return null;
  try {
    const parsed = JSON.parse(t);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed;
    }
  } catch {}
  return null;
}

// ---------------------------------------------------------------------------
// MIF v2 native adapter (with Shodh v1/v2 backward-compatible alias)
// ---------------------------------------------------------------------------

export class MifJsonAdapter implements MifAdapter {
  name() { return "MIF v2 JSON"; }
  formatId() { return "mif"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (!obj) return false;
    return "mif_version" in obj || data.includes('"shodh-memory"');
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    const version = parsed.mif_version || "";

    if (version === "1" || version.startsWith("1.")) {
      return this.convertV1(parsed);
    }
    // v2 or treat as v2
    if (!parsed.mif_version) parsed.mif_version = "2.0";
    if (!Array.isArray(parsed.memories)) parsed.memories = [];
    return parsed as MifDocument;
  }

  private convertV1(v1: any): MifDocument {
    const memories: Memory[] = [];
    for (const m of v1.memories || []) {
      if (!m.content) continue;
      const rawId: string = m.id || "";
      const id = ensureUuid(rawId.replace(/^mem_/, ""));
      const memoryType = (m.type || m.memory_type || "observation").toLowerCase();
      memories.push({
        id,
        content: m.content,
        memory_type: memoryType,
        created_at: parseDate(m.created_at),
        tags: m.tags || [],
      });
    }
    return {
      mif_version: "2.0",
      memories,
      generator: { name: "shodh-memory-v1-import", version: v1.mif_version || "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    return JSON.stringify(doc, null, 2);
  }
}

export class ShodhAdapter extends MifJsonAdapter {
  name() { return "Shodh Memory (MIF v2/v1)"; }
  formatId() { return "shodh"; }
}

// ---------------------------------------------------------------------------
// mem0 adapter
// ---------------------------------------------------------------------------

export class Mem0Adapter implements MifAdapter {
  name() { return "mem0"; }
  formatId() { return "mem0"; }

  detect(data: string): boolean {
    const items = tryParseJsonList(data);
    if (!items) return false;
    return "memory" in items[0] && !("mif_version" in items[0]);
  }

  toMif(data: string): MifDocument {
    const items: any[] = JSON.parse(data);
    const memories: Memory[] = [];
    let userId = "";

    const typeMap: Record<string, string> = {
      preference: "observation", preferences: "observation",
      decision: "decision", learning: "learning", fact: "learning",
      error: "error", mistake: "error", task: "task", todo: "task",
    };

    for (const item of items) {
      const memoryText = item.memory;
      if (!memoryText) continue;

      if (!userId && item.user_id) userId = item.user_id;

      const metadata: Record<string, unknown> = {};
      if (item.metadata && typeof item.metadata === "object") {
        for (const [k, v] of Object.entries(item.metadata)) {
          metadata[k] = v;
        }
      }

      const category = (typeof metadata.category === "string" ? metadata.category : "") as string;
      const memoryType = typeMap[category] || "observation";

      const rawTags = metadata.tags;
      const tags: string[] = typeof rawTags === "string"
        ? rawTags.split(",").map((t: string) => t.trim()).filter(Boolean)
        : Array.isArray(rawTags)
          ? rawTags.map(String)
          : [];

      memories.push({
        id: ensureUuid(item.id),
        content: memoryText,
        memory_type: memoryType,
        created_at: parseDate(item.created_at),
        tags,
        metadata,
        source: { source_type: "mem0" },
        agent_id: item.agent_id || undefined,
        user_id: item.user_id || undefined,
        external_id: item.id || undefined,
      });
    }

    const doc: MifDocument = {
      mif_version: "2.0",
      memories,
      generator: { name: "mem0-import", version: "1.0" },
    };
    if (userId) {
      doc.export_meta = { user_id: userId };
    }
    return doc;
  }

  fromMif(doc: MifDocument): string {
    const userId = (doc.export_meta as any)?.user_id || "";
    const items = doc.memories.map(m => {
      const obj: any = {
        id: m.id,
        memory: m.content,
        created_at: m.created_at,
        updated_at: m.updated_at || m.created_at,
      };
      const itemUserId = m.user_id || userId;
      if (itemUserId) obj.user_id = itemUserId;
      if (m.metadata && Object.keys(m.metadata).length > 0) obj.metadata = m.metadata;
      return obj;
    });
    return JSON.stringify(items, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Generic JSON adapter
// ---------------------------------------------------------------------------

export class GenericJsonAdapter implements MifAdapter {
  name() { return "Generic JSON"; }
  formatId() { return "generic"; }

  detect(data: string): boolean {
    const items = tryParseJsonList(data);
    return items !== null && "content" in items[0];
  }

  toMif(data: string): MifDocument {
    const items: any[] = JSON.parse(data);
    const memories: Memory[] = [];

    for (const item of items) {
      const content = item.content;
      if (!content) continue;

      const memoryType = (item.type || item.memory_type || "observation").toLowerCase();
      const created_at = parseDate(item.timestamp || item.created_at || item.date);
      const tags: string[] = Array.isArray(item.tags) ? item.tags.map(String) : [];

      const metadata: Record<string, unknown> = {};
      if (item.metadata && typeof item.metadata === "object") {
        for (const [k, v] of Object.entries(item.metadata)) {
          metadata[k] = v;
        }
      }

      memories.push({
        id: ensureUuid(item.id),
        content,
        memory_type: memoryType,
        created_at,
        tags,
        metadata,
        source: { source_type: "generic_json" },
        external_id: item.id || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "generic-json-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const items = doc.memories.map(m => {
      const obj: any = {
        id: m.id,
        content: m.content,
        type: m.memory_type || "observation",
        timestamp: m.created_at,
      };
      if (m.tags && m.tags.length > 0) obj.tags = m.tags;
      if (m.metadata && Object.keys(m.metadata).length > 0) obj.metadata = m.metadata;
      return obj;
    });
    return JSON.stringify(items, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Markdown adapter (YAML frontmatter)
// ---------------------------------------------------------------------------

export class MarkdownAdapter implements MifAdapter {
  name() { return "Markdown (YAML frontmatter)"; }
  formatId() { return "markdown"; }

  detect(data: string): boolean {
    return data.trimStart().startsWith("---");
  }

  toMif(data: string): MifDocument {
    const blocks = splitFrontmatterBlocks(data);
    const memories: Memory[] = [];

    for (const [frontmatter, body] of blocks) {
      const content = body.trim().replace(/\\---/g, "---");
      if (!content) continue;

      const fm = parseFrontmatter(frontmatter);
      const id = ensureUuid(fm.id);
      const memoryType = fm.type || "observation";
      const created_at = parseDate(fm.created_at || fm.date);

      let tags: string[] = [];
      if (fm.tags) {
        const cleaned = fm.tags.replace(/^\[/, "").replace(/\]$/, "");
        tags = cleaned.split(",").map(t => t.trim().replace(/^['"]|['"]$/g, "")).filter(Boolean);
      }

      const reserved = new Set(["type", "tags", "created_at", "date", "id"]);
      const metadata: Record<string, string> = {};
      for (const [k, v] of Object.entries(fm)) {
        if (!reserved.has(k)) metadata[k] = v;
      }

      memories.push({
        id,
        content,
        memory_type: memoryType,
        created_at,
        tags,
        metadata: Object.keys(metadata).length > 0 ? metadata : undefined,
        source: { source_type: "markdown" },
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "markdown-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const parts: string[] = [];
    for (const m of doc.memories) {
      let block = "---\n";
      block += `id: ${m.id}\n`;
      block += `type: ${m.memory_type || "observation"}\n`;
      block += `created_at: ${m.created_at}\n`;
      if (m.tags && m.tags.length > 0) {
        const quoted = m.tags.map(t => t.includes(",") ? `"${t}"` : t);
        block += `tags: [${quoted.join(", ")}]\n`;
      }
      block += "---\n";
      const escaped = m.content.split("\n").map(line => line.trim() === "---" ? "\\---" : line).join("\n");
      block += escaped + "\n";
      parts.push(block);
    }
    return parts.join("\n");
  }
}

// ---------------------------------------------------------------------------
// Markdown helpers
// ---------------------------------------------------------------------------

function splitFrontmatterBlocks(text: string): [string, string][] {
  const blocks: [string, string][] = [];
  const lines = text.split("\n");
  if (!lines.length || lines[0].trim() !== "---") return blocks;

  let i = 0;
  while (i < lines.length) {
    if (lines[i].trim() !== "---") { i++; continue; }
    i++; // skip opening ---

    const fmLines: string[] = [];
    while (i < lines.length && lines[i].trim() !== "---") {
      fmLines.push(lines[i]);
      i++;
    }
    if (i < lines.length) i++; // skip closing ---

    const bodyLines: string[] = [];
    while (i < lines.length && lines[i].trim() !== "---") {
      bodyLines.push(lines[i]);
      i++;
    }

    const fm = fmLines.join("\n");
    const body = bodyLines.join("\n");
    if (fm || body) blocks.push([fm, body]);
  }

  return blocks;
}

function parseFrontmatter(fm: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const line of fm.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const pos = trimmed.indexOf(":");
    if (pos > 0) {
      const key = trimmed.substring(0, pos).trim();
      const value = trimmed.substring(pos + 1).trim();
      if (key) result[key] = value;
    }
  }
  return result;
}

// ---------------------------------------------------------------------------
// CrewAI adapter (LTMSQLiteStorage JSON export)
// ---------------------------------------------------------------------------

export class CrewAIAdapter implements MifAdapter {
  name() { return "CrewAI"; }
  formatId() { return "crewai"; }

  detect(data: string): boolean {
    const items = tryParseJsonList(data);
    return items !== null && "task_description" in items[0];
  }

  toMif(data: string): MifDocument {
    const items: any[] = JSON.parse(data);
    const memories: Memory[] = [];

    for (const item of items) {
      const content = item.task_description;
      if (!content) continue;

      // Parse metadata (may be JSON string or object)
      let metadata: Record<string, unknown> = {};
      const rawMeta = item.metadata;
      if (typeof rawMeta === "string") {
        try { metadata = JSON.parse(rawMeta); } catch { metadata = { raw: rawMeta }; }
      } else if (rawMeta && typeof rawMeta === "object") {
        metadata = { ...rawMeta };
      }

      // Parse datetime (Unix timestamp string or ISO)
      let created_at: string;
      const rawDt = item.datetime;
      if (rawDt !== undefined && rawDt !== null && rawDt !== "") {
        const strDt = String(rawDt).trim();
        if (/^-?\d+(\.\d+)?$/.test(strDt)) {
          created_at = new Date(Number(strDt) * 1000).toISOString();
        } else {
          created_at = parseDate(strDt);
        }
      } else {
        created_at = parseDate(null);
      }

      // Preserve score in metadata
      if (item.score != null) {
        metadata.score = item.score;
      }

      memories.push({
        id: ensureUuid(),
        content,
        memory_type: "observation",
        created_at,
        metadata,
        source: { source_type: "crewai" },
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "crewai-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const items = doc.memories.map(m => {
      const meta = { ...(m.metadata || {}) };
      const score = meta.score;
      delete meta.score;

      const obj: any = {
        task_description: m.content,
        metadata: JSON.stringify(meta),
        datetime: String(new Date(m.created_at).getTime() / 1000),
      };
      if (score != null) obj.score = score;
      return obj;
    });
    return JSON.stringify(items, null, 2);
  }
}

// ---------------------------------------------------------------------------
// LangChain / LangMem adapter
// ---------------------------------------------------------------------------

export class LangChainAdapter implements MifAdapter {
  name() { return "LangChain"; }
  formatId() { return "langchain"; }

  detect(data: string): boolean {
    const items = tryParseJsonList(data);
    return items !== null && "namespace" in items[0] && "value" in items[0];
  }

  toMif(data: string): MifDocument {
    const items: any[] = JSON.parse(data);
    const memories: Memory[] = [];

    const typeMap: Record<string, string> = {
      memory: "observation",
      fact: "learning",
      preference: "observation",
      note: "observation",
    };

    for (const item of items) {
      const value = item.value;
      let content: string;
      let kind = "";

      if (typeof value === "string") {
        content = value;
      } else if (value && typeof value === "object") {
        content = value.content || "";
        kind = value.kind || "";
      } else {
        continue;
      }

      if (!content) continue;

      const rawType = kind.toLowerCase() || "observation";
      const memoryType = typeMap[rawType] || rawType || "observation";

      // Namespace → tags
      const namespace = item.namespace;
      const tags: string[] = Array.isArray(namespace) ? namespace.map(String) : [];

      // Metadata
      const metadata: Record<string, unknown> = {};
      if (item.score != null) metadata.score = item.score;

      memories.push({
        id: ensureUuid(),
        content,
        memory_type: memoryType,
        created_at: parseDate(item.created_at),
        updated_at: item.updated_at ? parseDate(item.updated_at) : undefined,
        tags,
        metadata: Object.keys(metadata).length > 0 ? metadata : undefined,
        source: { source_type: "langchain" },
        external_id: item.key || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "langchain-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const items = doc.memories.map(m => {
      const meta = { ...(m.metadata || {}) };
      const score = meta.score;
      delete meta.score;

      const kind = (m.memory_type || "observation").charAt(0).toUpperCase()
        + (m.memory_type || "observation").slice(1);

      const obj: any = {
        namespace: m.tags && m.tags.length > 0 ? m.tags : ["memories"],
        key: m.external_id || m.id,
        value: { kind, content: m.content },
        created_at: m.created_at,
      };
      if (m.updated_at) obj.updated_at = m.updated_at;
      if (score != null) obj.score = score;
      return obj;
    });
    return JSON.stringify(items, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Zep / Graphiti adapter (facts, episodes, and temporal knowledge graph)
// ---------------------------------------------------------------------------

export class ZepAdapter implements MifAdapter {
  name() { return "Zep / Graphiti"; }
  formatId() { return "zep"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (obj) {
      if ("mif_version" in obj) return false;
      return "facts" in obj || "edges" in obj || "episodes" in obj;
    }
    const items = tryParseJsonList(data);
    if (items) {
      const first = items[0];
      if ("fact" in first) return true;
      if ("source_node_uuid" in first && "target_node_uuid" in first) return true;
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    let facts: any[] = [];
    let episodes: any[] = [];
    let nodes: any[] = [];
    let edges: any[] = [];
    let userId: string | undefined;

    if (Array.isArray(parsed)) {
      facts = parsed;
    } else if (parsed && typeof parsed === "object") {
      facts = parsed.facts || [];
      episodes = parsed.episodes || [];
      nodes = parsed.nodes || [];
      edges = parsed.edges || [];
      userId = parsed.user_id;
    } else {
      throw new Error("Zep format requires a JSON object or array");
    }

    const memories: Memory[] = [];

    for (const item of facts) {
      if (!item || typeof item !== "object") continue;
      const content = item.fact || item.content || "";
      if (!content) continue;
      const rawId = item.uuid || item.id;
      const metadata: Record<string, unknown> = {};
      if (item.rating != null) metadata.score = item.rating;
      if (item.name) metadata.relation_type = item.name;

      const invalidRaw = item.invalid_at || item.expired_at;
      memories.push({
        id: ensureUuid(rawId),
        content,
        memory_type: "learning",
        created_at: parseDate(item.created_at),
        valid_from: item.valid_at ? parseDate(item.valid_at) : undefined,
        valid_until: invalidRaw ? parseDate(invalidRaw) : undefined,
        metadata: Object.keys(metadata).length > 0 ? metadata : undefined,
        source: { source_type: "zep" },
        user_id: item.user_id || userId || undefined,
        external_id: rawId || undefined,
      });
    }

    for (const ep of episodes) {
      if (!ep || typeof ep !== "object") continue;
      const content = ep.content || ep.data || "";
      if (!content) continue;
      const rawId = ep.uuid || ep.id;
      memories.push({
        id: ensureUuid(rawId),
        content,
        memory_type: ep.role ? "conversation" : "observation",
        created_at: parseDate(ep.created_at),
        source: { source_type: "zep", session_id: ep.session_id || undefined },
        user_id: ep.user_id || userId || undefined,
        external_id: rawId || undefined,
      });
    }

    let kg: KnowledgeGraph | undefined;
    if (nodes.length > 0 || edges.length > 0) {
      const graphEntities: GraphEntity[] = nodes
        .filter((n: any) => n && typeof n === "object" && n.name)
        .map((n: any) => ({
          id: String(n.uuid || n.id || ensureUuid()),
          name: String(n.name),
          types: Array.isArray(n.labels) ? n.labels.map(String) : [],
          summary: n.summary || undefined,
          created_at: n.created_at ? parseDate(n.created_at) : undefined,
        }));
      const graphRels: GraphRelationship[] = edges
        .filter((e: any) => e && typeof e === "object" && e.source_node_uuid && e.target_node_uuid)
        .map((e: any) => {
          const invalidRaw = e.invalid_at || e.expired_at;
          return {
            id: String(e.uuid || e.id || ensureUuid()),
            source_entity_id: String(e.source_node_uuid),
            target_entity_id: String(e.target_node_uuid),
            relation_type: String(e.name || e.relation_type || "relates_to"),
            context: e.fact || e.context || undefined,
            created_at: e.created_at ? parseDate(e.created_at) : undefined,
            invalidated_at: invalidRaw ? parseDate(invalidRaw) : null,
          };
        });
      if (graphEntities.length > 0 || graphRels.length > 0) {
        kg = { entities: graphEntities, relationships: graphRels };
      }
    }

    const doc: MifDocument = {
      mif_version: "2.0",
      memories,
      generator: { name: "zep-import", version: "1.0" },
    };
    if (kg) doc.knowledge_graph = kg;
    if (userId) doc.export_meta = { user_id: userId };
    return doc;
  }

  fromMif(doc: MifDocument): string {
    const facts = doc.memories.map(m => {
      const obj: any = {
        uuid: m.external_id || m.id,
        fact: m.content,
        created_at: m.created_at,
      };
      if (m.valid_from) obj.valid_at = m.valid_from;
      if (m.valid_until) obj.invalid_at = m.valid_until;
      if (m.metadata && m.metadata.score != null) obj.rating = m.metadata.score;
      return obj;
    });

    const out: any = { facts };
    if ((doc.export_meta as any)?.user_id) out.user_id = (doc.export_meta as any).user_id;

    if (doc.knowledge_graph) {
      out.nodes = (doc.knowledge_graph.entities || []).map(e => {
        const node: any = { uuid: e.id, name: e.name, labels: e.types || [] };
        if (e.summary) node.summary = e.summary;
        if (e.created_at) node.created_at = e.created_at;
        return node;
      });
      out.edges = (doc.knowledge_graph.relationships || []).map(r => {
        const edge: any = {
          uuid: r.id,
          source_node_uuid: r.source_entity_id,
          target_node_uuid: r.target_entity_id,
          name: r.relation_type,
        };
        if (r.context) edge.fact = r.context;
        if (r.created_at) edge.created_at = r.created_at;
        if (r.invalidated_at) edge.invalid_at = r.invalidated_at;
        return edge;
      });
    }

    return JSON.stringify(out, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Letta (MemGPT) adapter (core memory blocks + archival passages)
// ---------------------------------------------------------------------------

export class LettaAdapter implements MifAdapter {
  name() { return "Letta (MemGPT)"; }
  formatId() { return "letta"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (obj) {
      if ("mif_version" in obj) return false;
      return "passages" in obj || "core_memory" in obj || "memory_blocks" in obj;
    }
    const items = tryParseJsonList(data);
    if (items) {
      const first = items[0];
      return "text" in first && (
        "embedding_config" in first || "archive_id" in first || "passage_id" in first
      );
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    let blocks: any[] = [];
    let passages: any[] = [];
    let agentId: string | undefined;

    if (Array.isArray(parsed)) {
      passages = parsed;
    } else if (parsed && typeof parsed === "object") {
      blocks = parsed.memory_blocks || parsed.core_memory || [];
      passages = parsed.passages || [];
      agentId = parsed.agent_id;
    } else {
      throw new Error("Letta format requires a JSON object or array");
    }

    const memories: Memory[] = [];

    for (const block of blocks) {
      if (!block || typeof block !== "object" || !block.value) continue;
      const label = String(block.label || "core");
      const metadata: Record<string, unknown> = { block_label: label };
      if (block.description) metadata.description = block.description;
      if (block.limit != null) metadata.limit = block.limit;

      memories.push({
        id: ensureUuid(block.id),
        content: String(block.value),
        memory_type: "context",
        created_at: parseDate(block.created_at),
        tags: ["core_memory", label],
        metadata,
        source: { source_type: "letta" },
        agent_id: block.agent_id || agentId || undefined,
        external_id: block.id || undefined,
      });
    }

    for (const p of passages) {
      if (!p || typeof p !== "object") continue;
      const text = p.text || p.content || "";
      if (!text) continue;
      const tags = Array.isArray(p.tags) ? p.tags.map(String) : [];
      const meta = p.metadata && typeof p.metadata === "object" ? { ...p.metadata } : undefined;

      memories.push({
        id: ensureUuid(p.id),
        content: String(text),
        memory_type: "observation",
        created_at: parseDate(p.created_at),
        tags,
        metadata: meta,
        source: { source_type: "letta" },
        agent_id: p.agent_id || agentId || undefined,
        external_id: p.id || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "letta-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const memory_blocks: any[] = [];
    const passages: any[] = [];

    for (const m of doc.memories) {
      if (m.metadata && "block_label" in m.metadata) {
        const block: any = {
          id: m.external_id || m.id,
          label: m.metadata.block_label,
          value: m.content,
        };
        if (m.metadata.description) block.description = m.metadata.description;
        if (m.metadata.limit != null) block.limit = m.metadata.limit;
        memory_blocks.push(block);
      } else {
        const passage: any = {
          id: m.external_id || m.id,
          text: m.content,
          created_at: m.created_at,
        };
        if (m.tags && m.tags.length > 0) passage.tags = m.tags;
        if (m.metadata && Object.keys(m.metadata).length > 0) passage.metadata = m.metadata;
        if (m.agent_id) passage.agent_id = m.agent_id;
        passages.push(passage);
      }
    }

    return JSON.stringify({ memory_blocks, passages }, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Cognee (COGX) adapter (typed graph nodes + edges + evidence)
// ---------------------------------------------------------------------------

export class CogneeAdapter implements MifAdapter {
  name() { return "Cognee (COGX)"; }
  formatId() { return "cognee"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (!obj || "mif_version" in obj) return false;
    if ("dataset_name" in obj && ("nodes" in obj || "edges" in obj)) return true;
    if ("nodes" in obj && "edges" in obj && Array.isArray(obj.edges) && obj.edges.length > 0) {
      const first = obj.edges[0];
      if (first && typeof first === "object" && "source" in first && "target" in first) return true;
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("Cognee COGX format requires a JSON object");
    }

    const dataset: string | undefined = parsed.dataset_name || undefined;
    const nodes: any[] = parsed.nodes || [];
    const edges: any[] = parsed.edges || [];

    const memories: Memory[] = [];
    const entities: GraphEntity[] = [];
    const relationships: GraphRelationship[] = [];

    for (const n of nodes) {
      if (!n || typeof n !== "object") continue;
      const nid = String(n.id || ensureUuid());
      const labels: string[] = Array.isArray(n.labels) ? n.labels.map(String) : [];
      const props: Record<string, any> = n.properties && typeof n.properties === "object" ? { ...n.properties } : {};

      const text = props.text || props.content;
      if (text && labels.some(l => ["chunk", "document", "memory", "fact"].includes(l.toLowerCase()))) {
        const meta: Record<string, unknown> = {};
        for (const [k, v] of Object.entries(props)) {
          if (!["text", "content", "created_at"].includes(k)) meta[k] = v;
        }
        memories.push({
          id: ensureUuid(nid),
          content: String(text),
          memory_type: labels.includes("Fact") ? "learning" : "observation",
          created_at: parseDate(props.created_at),
          namespace: dataset,
          tags: labels.map(l => l.toLowerCase()),
          metadata: Object.keys(meta).length > 0 ? meta : undefined,
          source: { source_type: "cognee" },
          external_id: nid,
        });
      }

      const entityName = String(props.name || props.title || nid);
      const attrs: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(props)) {
        if (!["name", "summary", "created_at"].includes(k)) attrs[k] = v;
      }
      entities.push({
        id: nid,
        name: entityName,
        types: labels,
        attributes: Object.keys(attrs).length > 0 ? attrs : undefined,
        summary: props.summary || undefined,
        created_at: props.created_at ? parseDate(props.created_at) : undefined,
      });
    }

    for (const e of edges) {
      if (!e || typeof e !== "object" || !e.source || !e.target) continue;
      const eid = String(e.id || ensureUuid());
      const props: Record<string, any> = e.properties && typeof e.properties === "object" ? e.properties : {};

      let confidence: number | undefined;
      if (props.confidence && typeof props.confidence === "object" && typeof props.confidence.score === "number") {
        confidence = props.confidence.score;
      } else if (typeof props.confidence === "number") {
        confidence = props.confidence;
      }

      const sourceMemoryIds: string[] = [];
      if (Array.isArray(props.evidence)) {
        for (const ev of props.evidence) {
          if (ev && typeof ev === "object" && ev.ref) sourceMemoryIds.push(String(ev.ref));
          else if (typeof ev === "string") sourceMemoryIds.push(ev);
        }
      }

      relationships.push({
        id: eid,
        source_entity_id: String(e.source),
        target_entity_id: String(e.target),
        relation_type: String(e.type || "relates_to"),
        context: props.context || props.semantic_kind || undefined,
        confidence,
        created_at: props.valid_from ? parseDate(props.valid_from) : undefined,
        invalidated_at: props.valid_to ? parseDate(props.valid_to) : null,
        source_memory_ids: sourceMemoryIds.length > 0 ? sourceMemoryIds : undefined,
      });
    }

    const doc: MifDocument = {
      mif_version: "2.0",
      memories,
      generator: { name: "cognee-import", version: String(parsed.version || "1.0") },
    };
    if (entities.length > 0 || relationships.length > 0) {
      doc.knowledge_graph = { entities, relationships };
    }
    if (dataset) {
      doc.vendor_extensions = { cognee: { dataset_name: dataset } };
    }
    return doc;
  }

  fromMif(doc: MifDocument): string {
    const dataset =
      (doc.vendor_extensions as any)?.cognee?.dataset_name ||
      doc.memories.find(m => m.namespace)?.namespace ||
      "default";

    const nodes: any[] = [];
    const edges: any[] = [];

    if (doc.knowledge_graph) {
      for (const ent of doc.knowledge_graph.entities || []) {
        const props: any = { name: ent.name, ...(ent.attributes || {}) };
        if (ent.summary) props.summary = ent.summary;
        if (ent.created_at) props.created_at = ent.created_at;
        nodes.push({ id: ent.id, labels: ent.types && ent.types.length > 0 ? ent.types : ["Entity"], properties: props });
      }
      for (const rel of doc.knowledge_graph.relationships || []) {
        const props: any = {};
        if (rel.context) props.semantic_kind = rel.context;
        if (rel.created_at) props.valid_from = rel.created_at;
        if (rel.invalidated_at !== undefined) props.valid_to = rel.invalidated_at;
        if (rel.confidence != null) props.confidence = { score: rel.confidence };
        if (rel.source_memory_ids && rel.source_memory_ids.length > 0) {
          props.evidence = rel.source_memory_ids.map(ref => ({ role: "derived", ref }));
        }
        edges.push({
          id: rel.id,
          source: rel.source_entity_id,
          target: rel.target_entity_id,
          type: rel.relation_type,
          properties: props,
        });
      }
    }

    for (const m of doc.memories) {
      nodes.push({
        id: m.external_id || m.id,
        labels: ["Memory"],
        properties: { content: m.content, created_at: m.created_at, ...(m.metadata || {}) },
      });
    }

    return JSON.stringify({ dataset_name: dataset, version: "1.0", nodes, edges }, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Supermemory adapter (v5 namespace + v3/v4 containerTags)
// ---------------------------------------------------------------------------

export class SupermemoryAdapter implements MifAdapter {
  name() { return "Supermemory"; }
  formatId() { return "supermemory"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (obj && !("mif_version" in obj)) {
      if (("documents" in obj || "memories" in obj) && ("namespace" in obj || "containerTags" in obj || "containerTag" in obj)) {
        return true;
      }
    }
    const items = tryParseJsonList(data);
    if (items) {
      const first = items[0];
      if ("content" in first && ("containerTags" in first || "containerTag" in first || "customId" in first)) {
        return true;
      }
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    let defaultNs: string | undefined;
    let items: any[];
    if (Array.isArray(parsed)) {
      items = parsed;
    } else if (parsed && typeof parsed === "object") {
      defaultNs = parsed.namespace || parsed.containerTag || undefined;
      items = parsed.documents || parsed.memories || [];
    } else {
      throw new Error("Supermemory format requires a JSON object or array");
    }

    const memories: Memory[] = [];
    for (const item of items) {
      if (!item || typeof item !== "object" || !item.content) continue;
      const rawId = item.customId || item.id;
      const rawTags = item.containerTags;
      const tags: string[] = Array.isArray(rawTags)
        ? rawTags.map(String)
        : typeof rawTags === "string"
          ? [rawTags]
          : [];
      const ns = item.namespace || item.containerTag || defaultNs || (tags.length > 0 ? tags[0] : undefined);
      const expires = item.expiresAt || item.expires_at;
      const meta = item.metadata && typeof item.metadata === "object" ? { ...item.metadata } : undefined;

      memories.push({
        id: ensureUuid(rawId),
        content: String(item.content),
        memory_type: "observation",
        created_at: parseDate(item.createdAt || item.created_at),
        updated_at: item.updatedAt ? parseDate(item.updatedAt) : undefined,
        valid_until: expires ? parseDate(expires) : undefined,
        namespace: ns,
        tags,
        metadata: meta,
        source: { source_type: "supermemory" },
        external_id: rawId || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "supermemory-import", version: "5.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const ns = doc.memories.find(m => m.namespace)?.namespace || "default";
    const documents = doc.memories.map(m => {
      const obj: any = {
        id: m.external_id || m.id,
        content: m.content,
        createdAt: m.created_at,
      };
      if (m.updated_at) obj.updatedAt = m.updated_at;
      if (m.valid_until) obj.expiresAt = m.valid_until;
      if (m.tags && m.tags.length > 0) obj.containerTags = m.tags;
      if (m.metadata && Object.keys(m.metadata).length > 0) obj.metadata = m.metadata;
      return obj;
    });
    return JSON.stringify({ namespace: ns, documents }, null, 2);
  }
}

// ---------------------------------------------------------------------------
// Hindsight (Vectorize) adapter (banks + world/experience/observation items)
// ---------------------------------------------------------------------------

export class HindsightAdapter implements MifAdapter {
  name() { return "Hindsight"; }
  formatId() { return "hindsight"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (obj && !("mif_version" in obj)) {
      if ("bank_id" in obj && ("items" in obj || "memories" in obj)) return true;
    }
    const items = tryParseJsonList(data);
    if (items) {
      const first = items[0];
      if ("bank_id" in first && "content" in first) return true;
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    let defaultBank: string | undefined;
    let items: any[];
    if (Array.isArray(parsed)) {
      items = parsed;
    } else if (parsed && typeof parsed === "object") {
      defaultBank = parsed.bank_id || undefined;
      items = parsed.items || parsed.memories || [];
    } else {
      throw new Error("Hindsight format requires a JSON object or array");
    }

    const typeMap: Record<string, string> = {
      world: "learning",
      experience: "observation",
      observation: "observation",
    };

    const memories: Memory[] = [];
    for (const item of items) {
      if (!item || typeof item !== "object" || !item.content) continue;
      const rawType = String(item.type || "observation").toLowerCase();
      const memType = typeMap[rawType] || rawType;
      const bankId = item.bank_id || defaultBank;
      const meta: Record<string, unknown> =
        item.metadata && typeof item.metadata === "object" ? { ...item.metadata } : {};
      if (rawType === "world" || rawType === "experience") {
        if (!("hindsight_type" in meta)) meta.hindsight_type = rawType;
      }
      if (item.score != null) meta.score = item.score;

      memories.push({
        id: ensureUuid(item.id),
        content: String(item.content),
        memory_type: memType,
        created_at: parseDate(item.timestamp || item.created_at),
        namespace: bankId,
        metadata: Object.keys(meta).length > 0 ? meta : undefined,
        source: {
          source_type: "hindsight",
          trust_level: item.trust_level || undefined,
        },
        external_id: item.id || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "hindsight-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const bank_id = doc.memories.find(m => m.namespace)?.namespace || "default";
    const items = doc.memories.map(m => {
      const meta = { ...(m.metadata || {}) };
      const hType = (meta.hindsight_type as string) || (m.memory_type === "learning" ? "world" : "observation");
      delete meta.hindsight_type;

      const obj: any = {
        id: m.external_id || m.id,
        content: m.content,
        type: hType,
        timestamp: m.created_at,
      };
      if (m.source?.trust_level) obj.trust_level = m.source.trust_level;
      if (Object.keys(meta).length > 0) obj.metadata = meta;
      return obj;
    });
    return JSON.stringify({ bank_id, items }, null, 2);
  }
}

// ---------------------------------------------------------------------------
// PAM (Portable AI Memory) bridge adapter
// ---------------------------------------------------------------------------

export class PamAdapter implements MifAdapter {
  name() { return "PAM (Portable AI Memory)"; }
  formatId() { return "pam"; }

  detect(data: string): boolean {
    const obj = tryParseJsonObject(data);
    if (obj && !("mif_version" in obj)) {
      if ("memory_id" in obj && "content" in obj) return true;
      if (Array.isArray(obj.records) && obj.records.length > 0) {
        const first = obj.records[0];
        if (first && typeof first === "object" && "memory_id" in first) return true;
      }
    }
    const items = tryParseJsonList(data);
    if (items) {
      const first = items[0];
      if ("memory_id" in first && "content" in first) return true;
    }
    return false;
  }

  toMif(data: string): MifDocument {
    const parsed = JSON.parse(data);
    let records: any[];
    if (Array.isArray(parsed)) {
      records = parsed;
    } else if (parsed && typeof parsed === "object" && Array.isArray(parsed.records)) {
      records = parsed.records;
    } else if (parsed && typeof parsed === "object" && "memory_id" in parsed) {
      records = [parsed];
    } else {
      throw new Error("PAM format requires a PAM record object or array of records");
    }

    const memories: Memory[] = [];
    for (const rec of records) {
      if (!rec || typeof rec !== "object") continue;
      const rawContent = rec.content;
      const meta: Record<string, unknown> = {};
      let content = "";
      if (rawContent && typeof rawContent === "object") {
        content = String(rawContent.subject || rawContent.text || "");
        if (rawContent.confidence != null) meta.score = rawContent.confidence;
        if (rawContent.decay_factor != null) meta.decay_factor = rawContent.decay_factor;
      } else {
        content = String(rawContent || "");
      }
      if (!content) continue;

      const prov = rec.provenance && typeof rec.provenance === "object" ? rec.provenance : {};
      if (prov.extraction_method) meta.extraction_method = prov.extraction_method;

      const related: string[] = [];
      if (Array.isArray(rec.relations)) {
        for (const rel of rec.relations) {
          if (rel && typeof rel === "object" && rel.target_memory_id) {
            related.push(String(rel.target_memory_id));
          }
        }
      }

      memories.push({
        id: ensureUuid(rec.memory_id),
        content,
        memory_type: String(rec.type || "observation"),
        created_at: parseDate(rec.timestamp),
        namespace: rec.scope || undefined,
        metadata: Object.keys(meta).length > 0 ? meta : undefined,
        source: {
          source_type: "pam",
          session_id: prov.source_session || undefined,
          agent_name: prov.source_agent || undefined,
          trust_level: prov.trust_level || undefined,
        },
        related_memory_ids: related.length > 0 ? related : undefined,
        external_id: rec.memory_id || undefined,
      });
    }

    return {
      mif_version: "2.0",
      memories,
      generator: { name: "pam-import", version: "1.0" },
    };
  }

  fromMif(doc: MifDocument): string {
    const records = doc.memories.map(m => {
      const contentObj: any = { subject: m.content };
      if (m.metadata?.score != null) contentObj.confidence = m.metadata.score;
      if (m.metadata?.decay_factor != null) contentObj.decay_factor = m.metadata.decay_factor;

      const rec: any = {
        version: "1.0",
        memory_id: m.external_id || m.id,
        timestamp: m.created_at,
        type: m.memory_type || "observation",
        content: contentObj,
      };
      if (m.namespace) rec.scope = m.namespace;
      if (m.source) {
        const prov: any = {};
        if (m.source.agent_name) prov.source_agent = m.source.agent_name;
        if (m.source.session_id) prov.source_session = m.source.session_id;
        if (m.source.trust_level) prov.trust_level = m.source.trust_level;
        if (Object.keys(prov).length > 0) rec.provenance = prov;
      }
      if (m.related_memory_ids && m.related_memory_ids.length > 0) {
        rec.relations = m.related_memory_ids.map(rid => ({
          target_memory_id: rid,
          relation_type: "related",
        }));
      }
      return rec;
    });
    return JSON.stringify({ version: "1.0", records }, null, 2);
  }
}
