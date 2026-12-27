use alpha_memory_policy::knowledge::{RelationKind, SourceProvenance};
use alpha_memory_policy::rust_extractor::extract_rust_imports;

fn provenance() -> SourceProvenance {
    SourceProvenance {
        project_id: "alpha-project".into(),
        source_root_id: "approved-root".into(),
        relative_path: "src/lib.rs".into(),
        source_commit: None,
        extractor: "alpha-rust".into(),
        extractor_version: "0.1.0".into(),
        language: "rust".into(),
    }
}

#[test]
fn extracts_named_and_grouped_imports_with_module_provenance() {
    let source = br#"
        use std::collections::HashMap;
        use crate::store::{MemoryStore, StoreError};
        use std::io::*;
        mod worker {
            use crate::queue::Job;
        }
    "#;

    let relations = extract_rust_imports(source, provenance()).unwrap();
    let pairs: Vec<_> = relations
        .iter()
        .map(|relation| {
            (
                relation.source_qualified_name.as_str(),
                relation.target_qualified_name.as_str(),
            )
        })
        .collect();

    assert!(pairs.contains(&("crate", "std::collections::HashMap")));
    assert!(pairs.contains(&("crate", "crate::store::MemoryStore")));
    assert!(pairs.contains(&("crate", "crate::store::StoreError")));
    assert!(pairs.contains(&("worker", "crate::queue::Job")));
    assert!(!pairs.iter().any(|(_, target)| target.ends_with("::*")));
    assert!(relations
        .iter()
        .all(|relation| relation.kind == RelationKind::Imports));
    assert!(relations.iter().all(|relation| relation.validate().is_ok()));
}

#[test]
fn rejects_invalid_import_syntax_without_exposing_source() {
    let result = extract_rust_imports(b"use std::{;", provenance());
    assert!(result.is_err());
}

#[test]
fn rejects_unsafe_provenance_for_import_extraction() {
    let mut source = provenance();
    source.relative_path = "../private.rs".into();
    assert!(extract_rust_imports(b"use std::fmt;", source).is_err());
}

#[test]
fn rejects_import_source_exceeding_syntax_depth_limit() {
    let source = format!("{}0{}", "(".repeat(129), ")".repeat(129));
    assert!(extract_rust_imports(source.as_bytes(), provenance()).is_err());
}

#[test]
fn rejects_import_output_overflow_instead_of_silently_truncating() {
    let mut source = String::new();
    for index in 0..10_001 {
        source.push_str(&format!("use crate::module_{index}::Item;\n"));
    }
    let result = extract_rust_imports(source.as_bytes(), provenance());
    assert!(matches!(
        result,
        Err(alpha_memory_policy::rust_extractor::RustExtractError::TooManySymbols)
    ));
}
