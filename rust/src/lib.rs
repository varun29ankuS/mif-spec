//! # mif-spec
//!
//! Rust types, validation, SHA-256 deduplication, and canonical checksums for
//! the **Memory Interchange Format (MIF v2.0)**.
//!
//! ```rust
//! use mif_spec::{MifDocument, Memory, deduplicate, compute_checksum};
//!
//! let doc = MifDocument::new(vec![
//!     Memory::new("User prefers dark mode"),
//!     Memory::new("User prefers dark mode"),
//! ]);
//! let (deduped, removed) = deduplicate(&doc);
//! assert_eq!(removed, 1);
//! assert!(compute_checksum(&deduped).starts_with("sha256:"));
//! ```

pub mod models;
pub mod validate;

pub use models::{
    Embedding, EntityReference, ExportMeta, Generator, GraphEntity, GraphRelationship,
    KnowledgeGraph, Memory, MifDocument, PrivacyMeta, Source,
};
pub use validate::{compute_checksum, deduplicate, validate_deep, validate_schema};
