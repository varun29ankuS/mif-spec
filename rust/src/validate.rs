//! Schema-level validation, deep semantic validation, SHA-256 deduplication, and checksums.

use crate::models::MifDocument;
use chrono::{DateTime, FixedOffset};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap, HashSet};
use uuid::Uuid;

fn parse_iso8601(s: &str) -> Option<DateTime<FixedOffset>> {
    DateTime::parse_from_rfc3339(s).ok()
}

fn is_valid_uuid(s: &str) -> bool {
    Uuid::parse_str(s).is_ok()
}

fn is_valid_sha256_checksum(s: &str) -> bool {
    match s.strip_prefix("sha256:") {
        Some(hex) if !hex.is_empty() => hex.chars().all(|c| c.is_ascii_hexdigit()),
        _ => false,
    }
}

/// Validate a raw MIF JSON string against MIF v2.0 structural & format rules
/// (mirrors `mif-v2.schema.json`).
pub fn validate_schema(data: &str) -> Result<(), Vec<String>> {
    let root: Value = match serde_json::from_str(data) {
        Ok(v) => v,
        Err(e) => return Err(vec![format!("Invalid JSON: {e}")]),
    };

    let obj = match root.as_object() {
        Some(o) => o,
        None => return Err(vec!["Document root must be a JSON object.".to_string()]),
    };

    let mut errors = Vec::new();

    match obj.get("mif_version").and_then(Value::as_str) {
        Some(v) if v.starts_with("2.") => {}
        Some(v) => errors.push(format!(
            "[mif_version] value '{v}' does not match pattern '^2\\.'"
        )),
        None => errors.push("[(root)] missing required field 'mif_version'.".to_string()),
    }

    if let Some(meta) = obj.get("export_meta") {
        if let Some(mobj) = meta.as_object() {
            if let Some(id) = mobj.get("id").and_then(Value::as_str) {
                if !is_valid_uuid(id) {
                    errors.push(format!("[export_meta -> id] '{id}' is not a valid UUID."));
                }
            }
            if let Some(ts) = mobj.get("created_at").and_then(Value::as_str) {
                if parse_iso8601(ts).is_none() {
                    errors.push(format!(
                        "[export_meta -> created_at] '{ts}' is not a valid ISO 8601 date-time."
                    ));
                }
            }
            if let Some(chk) = mobj.get("checksum").and_then(Value::as_str) {
                if !is_valid_sha256_checksum(chk) {
                    errors.push(format!(
                        "[export_meta -> checksum] '{chk}' does not match '^sha256:[a-fA-F0-9]+$'."
                    ));
                }
            }
        } else {
            errors.push("[export_meta] expected object.".to_string());
        }
    }

    match obj.get("memories") {
        None => errors.push("[(root)] missing required field 'memories'.".to_string()),
        Some(Value::Array(memories)) => {
            for (i, mem) in memories.iter().enumerate() {
                let mobj = match mem.as_object() {
                    Some(o) => o,
                    None => {
                        errors.push(format!("[memories[{i}]] expected object."));
                        continue;
                    }
                };
                match mobj.get("id").and_then(Value::as_str) {
                    Some(id) if is_valid_uuid(id) => {}
                    Some(id) => errors.push(format!("[memories[{i}] -> id] '{id}' is not a valid UUID.")),
                    None => errors.push(format!("[memories[{i}]] missing required field 'id'.")),
                }
                if mobj.get("content").and_then(Value::as_str).is_none() {
                    errors.push(format!("[memories[{i}]] missing required field 'content'."));
                }
                match mobj.get("created_at").and_then(Value::as_str) {
                    Some(ts) if parse_iso8601(ts).is_some() => {}
                    Some(ts) => errors.push(format!(
                        "[memories[{i}] -> created_at] '{ts}' is not a valid ISO 8601 date-time."
                    )),
                    None => errors.push(format!("[memories[{i}]] missing required field 'created_at'.")),
                }
                for opt_ts in ["updated_at", "valid_from", "valid_until"] {
                    if let Some(val) = mobj.get(opt_ts) {
                        if !val.is_null() {
                            match val.as_str() {
                                Some(ts) if parse_iso8601(ts).is_some() => {}
                                _ => errors.push(format!(
                                    "[memories[{i}] -> {opt_ts}] is not a valid ISO 8601 date-time."
                                )),
                            }
                        }
                    }
                }
            }
        }
        Some(_) => errors.push("[memories] expected array.".to_string()),
    }

    if errors.is_empty() {
        Ok(())
    } else {
        Err(errors)
    }
}

/// Perform deep semantic validation (9 checks matching Python `validate_deep` & TS `validateDeep`).
pub fn validate_deep(data: &str) -> Result<(), Vec<String>> {
    let root: Value = match serde_json::from_str(data) {
        Ok(v) => v,
        Err(e) => return Err(vec![format!("Invalid JSON: {e}")]),
    };

    let obj = match root.as_object() {
        Some(o) => o,
        None => return Err(vec!["Document root must be a JSON object.".to_string()]),
    };

    let memories = match obj.get("memories") {
        Some(Value::Array(arr)) => arr,
        None => &Vec::new(),
        Some(_) => return Err(vec!["'memories' field must be a JSON array.".to_string()]),
    };

    let mut warnings = Vec::new();
    let mut seen_memory_ids: HashMap<String, usize> = HashMap::new();

    for (idx, mem) in memories.iter().enumerate() {
        let Some(mobj) = mem.as_object() else {
            warnings.push(format!("memories[{idx}]: entry is not a JSON object, skipping."));
            continue;
        };
        match mobj.get("id") {
            None | Some(Value::Null) => warnings.push(format!("memories[{idx}]: missing 'id' field.")),
            Some(Value::String(id)) if is_valid_uuid(id) => {
                if let Some(first) = seen_memory_ids.get(id) {
                    warnings.push(format!(
                        "memories[{idx}]: duplicate 'id' '{id}' (first seen at index {first})."
                    ));
                } else {
                    seen_memory_ids.insert(id.clone(), idx);
                }
            }
            Some(other) => warnings.push(format!(
                "memories[{idx}]: 'id' value {other} is not a valid UUID."
            )),
        }
    }

    for (idx, mem) in memories.iter().enumerate() {
        let Some(mobj) = mem.as_object() else { continue };
        let label = format!(
            "memories[{idx}] (id='{}')",
            mobj.get("id").and_then(Value::as_str).unwrap_or("<missing>")
        );

        if let Some(Value::Array(related)) = mobj.get("related_memory_ids") {
            for r in related {
                match r.as_str() {
                    None => warnings.push(format!("{label}: related_memory_ids entry {r} is not a string.")),
                    Some(ref_id) if !seen_memory_ids.contains_key(ref_id) => {
                        warnings.push(format!(
                            "{label}: related_memory_ids references unknown memory id '{ref_id}'."
                        ));
                    }
                    _ => {}
                }
            }
        }

        if let Some(parent) = mobj.get("parent_id") {
            if !parent.is_null() {
                match parent.as_str() {
                    None => warnings.push(format!("{label}: 'parent_id' must be a string.")),
                    Some(pid) if !seen_memory_ids.contains_key(pid) => {
                        warnings.push(format!(
                            "{label}: 'parent_id' references unknown memory id '{pid}'."
                        ));
                    }
                    _ => {}
                }
            }
        }

        let created_dt = mobj.get("created_at").and_then(|v| {
            if v.is_null() {
                return None;
            }
            match v.as_str().and_then(parse_iso8601) {
                Some(dt) => Some(dt),
                None => {
                    warnings.push(format!("{label}: 'created_at' value {v} is not valid ISO 8601."));
                    None
                }
            }
        });

        if let Some(upd) = mobj.get("updated_at") {
            if !upd.is_null() {
                match upd.as_str().and_then(parse_iso8601) {
                    None => warnings.push(format!("{label}: 'updated_at' value {upd} is not valid ISO 8601.")),
                    Some(upd_dt) => {
                        if let Some(crt_dt) = created_dt {
                            if upd_dt < crt_dt {
                                warnings.push(format!(
                                    "{label}: 'updated_at' is before 'created_at'."
                                ));
                            }
                        }
                    }
                }
            }
        }

        if let Some(Value::Object(emb)) = mobj.get("embeddings") {
            if let (Some(dims), Some(Value::Array(vec))) =
                (emb.get("dimensions").and_then(Value::as_u64), emb.get("vector"))
            {
                if vec.len() as u64 != dims {
                    warnings.push(format!(
                        "{label}: embedding 'vector' has {} elements but 'dimensions' is {dims}.",
                        vec.len()
                    ));
                }
            }
        }
    }

    if let Some(Value::Object(kg)) = obj.get("knowledge_graph") {
        let mut seen_entities: HashMap<String, usize> = HashMap::new();
        if let Some(Value::Array(entities)) = kg.get("entities") {
            for (eidx, ent) in entities.iter().enumerate() {
                let Some(eobj) = ent.as_object() else {
                    warnings.push(format!("knowledge_graph.entities[{eidx}]: entry is not a JSON object."));
                    continue;
                };
                match eobj.get("id").and_then(Value::as_str) {
                    None => warnings.push(format!("knowledge_graph.entities[{eidx}]: missing or non-string 'id'.")),
                    Some(eid) => {
                        if let Some(first) = seen_entities.get(eid) {
                            warnings.push(format!(
                                "knowledge_graph.entities[{eidx}]: duplicate entity id '{eid}' (first seen at index {first})."
                            ));
                        } else {
                            seen_entities.insert(eid.to_string(), eidx);
                        }
                    }
                }
            }
        }
        if let Some(Value::Array(rels)) = kg.get("relationships") {
            for (ridx, rel) in rels.iter().enumerate() {
                let Some(robj) = rel.as_object() else {
                    warnings.push(format!("knowledge_graph.relationships[{ridx}]: entry is not a JSON object."));
                    continue;
                };
                for field in ["source_entity_id", "target_entity_id"] {
                    match robj.get(field).and_then(Value::as_str) {
                        None => warnings.push(format!(
                            "knowledge_graph.relationships[{ridx}]: missing or non-string '{field}'."
                        )),
                        Some(eid) if !seen_entities.contains_key(eid) => {
                            warnings.push(format!(
                                "knowledge_graph.relationships[{ridx}]: '{field}' '{eid}' does not exist in knowledge_graph.entities."
                            ));
                        }
                        _ => {}
                    }
                }
            }
        }
    }

    if warnings.is_empty() {
        Ok(())
    } else {
        Err(warnings)
    }
}

/// Deduplicate memories by SHA-256 hash of `content` per MIF spec section 6.
/// Returns `(deduplicated_document, duplicates_removed)`.
pub fn deduplicate(doc: &MifDocument) -> (MifDocument, usize) {
    let mut seen = HashSet::new();
    let mut unique = Vec::with_capacity(doc.memories.len());

    for mem in &doc.memories {
        let mut hasher = Sha256::new();
        hasher.update(mem.content.as_bytes());
        let hash = hasher.finalize();
        if seen.insert(hash) {
            unique.push(mem.clone());
        }
    }

    let removed = doc.memories.len() - unique.len();
    let mut out = doc.clone();
    out.memories = unique;
    (out, removed)
}

fn canonicalize_value(v: &Value) -> Value {
    match v {
        Value::Object(map) => {
            let sorted: BTreeMap<String, Value> = map
                .iter()
                .map(|(k, val)| (k.clone(), canonicalize_value(val)))
                .collect();
            Value::Object(sorted.into_iter().collect())
        }
        Value::Array(arr) => Value::Array(arr.iter().map(canonicalize_value).collect()),
        other => other.clone(),
    }
}

/// Compute the canonical `export_meta.checksum` (`sha256:<hex>`) over `doc.memories`
/// per MIF v2.0 spec section 2.
pub fn compute_checksum(doc: &MifDocument) -> String {
    let val = serde_json::to_value(&doc.memories).unwrap_or(Value::Array(Vec::new()));
    let canonical = canonicalize_value(&val);
    let compact = serde_json::to_string(&canonical).unwrap_or_default();
    let mut hasher = Sha256::new();
    hasher.update(compact.as_bytes());
    let digest = hasher.finalize();
    let hex: String = digest.iter().map(|b| format!("{b:02x}")).collect();
    format!("sha256:{hex}")
}
