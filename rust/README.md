# `mif-spec` (Rust)

Idiomatic Rust types, validation, SHA-256 deduplication, and canonical checksums for the [Memory Interchange Format (MIF v2.0)](../spec/mif-v2.md).

Designed for Rust AI memory engines (`shodh-memory`, `memvid`, `agentic-memory`, `mem0-rust`, `akar`, `engram-mcp`, `tower-mcp`) with zero async runtime lock-in and automatic lossless preservation of unknown fields via `#[serde(flatten)]`.

## Usage

```rust
use mif_spec::{MifDocument, Memory, validate_schema, validate_deep, deduplicate, compute_checksum};

let doc = MifDocument::new(vec![
    Memory::new("User prefers dark mode"),
]);

let json = doc.to_json_pretty()?;
validate_schema(&json).expect("valid MIF v2");
validate_deep(&json).expect("semantically valid");

let (deduped, removed) = deduplicate(&doc);
let checksum = compute_checksum(&deduped);
```

## Running Tests

Runs against the shared `../conformance/` fixture suite:

```bash
cargo test
```
