# MIF v2 Conformance Suite

Language-agnostic JSON fixtures for verifying that a memory system, parser, or validator conforms to [MIF v2.0](../spec/mif-v2.md).

## Fixture Layout

| Directory | Expected Schema Result | Expected Deep Semantic Result |
|-----------|------------------------|-------------------------------|
| `valid/` | **PASS** | **PASS** (0 warnings) |
| `invalid/` | **FAIL** | **FAIL** |
| `semantic_warnings/` | **PASS** (structurally valid JSON Schema) | **WARN / FAIL** (`validate_deep` catches semantic issues) |

## Running Against `mif-tools`

```bash
python conformance/run_conformance.py
```

## Making Your Memory System MIF v2 Compatible

1. **Export:** Emit JSON matching `schema/mif-v2.schema.json` with `mif_version: "2.0"` and `memories: [...]` (each with `id`, `content`, `created_at`).
2. **Import:** Accept every document in `conformance/valid/` without error, reject `conformance/invalid/`, deduplicate by SHA-256 of `content`, and ignore unknown fields.
3. **Round-trip:** Preserve `vendor_extensions` and unknown fields when re-exporting.

### Badge

Once your implementation passes the conformance suite:

```markdown
[![MIF v2 Compatible](https://img.shields.io/badge/MIF-v2%20Compatible-brightgreen)](https://github.com/varun29ankuS/mif-spec)
```
