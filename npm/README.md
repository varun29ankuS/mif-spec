# @varunshodh/mif-tools

Vendor-neutral memory portability for AI agents. Convert between 12 memory formats (mem0, CrewAI, LangChain, Cognee, Zep/Graphiti, Letta, Supermemory, Hindsight, PAM, markdown, generic JSON) and the [Memory Interchange Format (MIF)](https://github.com/varun29ankuS/mif-spec).

## Install

```bash
npm install @varunshodh/mif-tools
```

## CLI

```bash
# Convert mem0 export to MIF
npx mif convert memories.json --from mem0 --to mif -o output.mif.json

# Auto-detect format and deduplicate
npx mif convert memories.json --dedupe -o output.mif.json

# Validate MIF document (--strict fails on semantic warnings)
npx mif validate --strict memories.mif.json

# List available formats
npx mif formats
```

## API

```typescript
import { load, dump, convert, listFormats, AdapterRegistry } from '@varunshodh/mif-tools';

// Load from any format (auto-detects)
const doc = load(inputJson);
console.log(`${doc.memories.length} memories loaded`);

// Convert between formats
const markdown = dump(doc, 'markdown');
const mifJson = dump(doc, 'mif');

// One-liner conversion
const result = convert(inputData, { fromFormat: 'mem0', toFormat: 'mif' });

// List supported formats
const formats = listFormats();
```

## Supported Formats

| Format | ID | Description |
|--------|----|-------------|
| MIF v2 | `mif` *(alias: `shodh`)* | Native MIF v2 JSON, lossless round-trip |
| mem0 | `mem0` | mem0 / OpenMemory JSON array |
| CrewAI | `crewai` | CrewAI LTMSQLiteStorage export |
| LangChain | `langchain` | LangChain/LangMem Item export |
| Cognee (COGX) | `cognee` | Cognee graph, chunks & evidence export |
| Zep / Graphiti | `zep` | Zep/Graphiti facts & temporal knowledge graph |
| Letta (MemGPT) | `letta` | Letta archival passages & core memory blocks |
| Supermemory | `supermemory` | Supermemory v5 (`namespace`) & v3/v4 (`containerTags`) |
| Hindsight | `hindsight` | Vectorize Hindsight bank exports |
| PAM | `pam` | Portable AI Memory bridge adapter |
| Generic JSON | `generic` | JSON array with `content` field |
| Markdown | `markdown` | YAML frontmatter blocks |

## Docs

Full documentation: https://varun29ankuS.github.io/mif-spec/

## License

Apache 2.0
