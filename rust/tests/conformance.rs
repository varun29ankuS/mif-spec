use mif_spec::{
    compute_checksum, deduplicate, validate_deep, validate_schema, Memory, MifDocument,
};
use std::fs;
use std::path::PathBuf;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ crate should live inside mif-spec repo")
        .to_path_buf()
}

#[test]
fn conformance_valid_fixtures_pass_and_roundtrip() {
    let dir = repo_root().join("conformance").join("valid");
    let mut count = 0;
    for entry in fs::read_dir(&dir).expect("read conformance/valid") {
        let path = entry.unwrap().path();
        if path.extension().and_then(|s| s.to_str()) != Some("json") {
            continue;
        }
        let raw = fs::read_to_string(&path).unwrap();
        assert!(
            validate_schema(&raw).is_ok(),
            "Expected schema PASS for {}: {:?}",
            path.display(),
            validate_schema(&raw)
        );
        assert!(
            validate_deep(&raw).is_ok(),
            "Expected deep PASS for {}: {:?}",
            path.display(),
            validate_deep(&raw)
        );

        let doc = MifDocument::from_json(&raw).expect("parse MifDocument");
        let rt = doc.to_json_pretty().expect("serialize MifDocument");
        assert!(
            validate_schema(&rt).is_ok(),
            "Round-trip failed schema validation for {}",
            path.display()
        );
        count += 1;
    }
    assert!(count >= 5, "expected at least 5 valid fixtures, found {count}");
}

#[test]
fn conformance_invalid_fixtures_fail_schema() {
    let dir = repo_root().join("conformance").join("invalid");
    let mut count = 0;
    for entry in fs::read_dir(&dir).expect("read conformance/invalid") {
        let path = entry.unwrap().path();
        if path.extension().and_then(|s| s.to_str()) != Some("json") {
            continue;
        }
        let raw = fs::read_to_string(&path).unwrap();
        assert!(
            validate_schema(&raw).is_err(),
            "Expected schema FAIL for {}",
            path.display()
        );
        count += 1;
    }
    assert!(count >= 5, "expected at least 5 invalid fixtures, found {count}");
}

#[test]
fn conformance_semantic_warning_fixtures_pass_schema_and_fail_deep() {
    let dir = repo_root().join("conformance").join("semantic_warnings");
    let mut count = 0;
    for entry in fs::read_dir(&dir).expect("read conformance/semantic_warnings") {
        let path = entry.unwrap().path();
        if path.extension().and_then(|s| s.to_str()) != Some("json") {
            continue;
        }
        let raw = fs::read_to_string(&path).unwrap();
        assert!(
            validate_schema(&raw).is_ok(),
            "Expected schema PASS for {}: {:?}",
            path.display(),
            validate_schema(&raw)
        );
        assert!(
            validate_deep(&raw).is_err(),
            "Expected deep warning for {}",
            path.display()
        );
        count += 1;
    }
    assert!(count >= 3, "expected at least 3 semantic warning fixtures, found {count}");
}

#[test]
fn unknown_fields_roundtrip_losslessly() {
    let path = repo_root()
        .join("conformance")
        .join("valid")
        .join("02-unknown-fields-roundtrip.mif.json");
    let raw = fs::read_to_string(&path).unwrap();
    let doc = MifDocument::from_json(&raw).unwrap();

    assert_eq!(
        doc.extra.get("x_custom_top_level").and_then(|v| v.as_str()),
        Some("preserve-me")
    );
    assert_eq!(
        doc.memories[0].extra.get("x_memory_extra").and_then(|v| v.as_bool()),
        Some(true)
    );
    assert!(doc.memories[0].entities[0].extra.contains_key("x_uri"));
    assert!(doc.memories[0].embeddings.as_ref().unwrap().extra.contains_key("x_quantization"));
    assert!(doc.memories[0].source.as_ref().unwrap().extra.contains_key("x_channel"));
}

#[test]
fn deduplicate_and_checksum() {
    let doc = MifDocument::new(vec![
        Memory::new("Prefers Rust"),
        Memory::new("Prefers Rust"),
        Memory::new("Uses RocksDB"),
    ]);
    let (deduped, removed) = deduplicate(&doc);
    assert_eq!(removed, 1);
    assert_eq!(deduped.memories.len(), 2);

    let chk1 = compute_checksum(&deduped);
    let chk2 = compute_checksum(&deduped);
    assert!(chk1.starts_with("sha256:"));
    assert_eq!(chk1.len(), 7 + 64);
    assert_eq!(chk1, chk2);
}
