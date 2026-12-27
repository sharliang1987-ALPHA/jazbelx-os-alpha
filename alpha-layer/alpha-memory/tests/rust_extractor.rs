use alpha_memory_policy::knowledge::{SourceProvenance, SymbolKind};
use alpha_memory_policy::rust_extractor::{
    extract_rust_symbols, RustExtractError, MAX_RUST_SOURCE_BYTES,
};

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
fn extracts_only_structural_rust_symbol_metadata() {
    let source = br#"
        pub struct MemoryStore;
        pub enum State { Active, Revoked }
        pub trait Reader { fn read(&self); }
        pub fn start_worker() {}
        impl MemoryStore {
            pub fn open() {}
        }
    "#;

    let symbols = extract_rust_symbols(source, provenance()).unwrap();
    let names: Vec<_> = symbols
        .iter()
        .map(|item| item.qualified_name.as_str())
        .collect();

    assert!(names.contains(&"MemoryStore"));
    assert!(names.contains(&"State"));
    assert!(names.contains(&"Reader"));
    assert!(names.contains(&"Reader::read"));
    assert!(names.contains(&"start_worker"));
    assert!(names.contains(&"MemoryStore::open"));
    assert!(symbols.iter().all(|item| item.validate().is_ok()));
    assert!(symbols.iter().any(|item| item.kind == SymbolKind::Function));
}

#[test]
fn rejects_invalid_syntax_without_returning_source() {
    let result = extract_rust_symbols(b"pub fn broken( {", provenance());
    assert!(matches!(result, Err(RustExtractError::Parse(_))));
}

#[test]
fn rejects_secret_markers_before_parsing() {
    let result = extract_rust_symbols(b"// API_KEY=private\npub fn safe() {}", provenance());
    assert!(matches!(result, Err(RustExtractError::Parse(_))));
}

#[test]
fn enforces_source_size_limit_before_parsing() {
    let source = vec![b' '; MAX_RUST_SOURCE_BYTES + 1];
    let result = extract_rust_symbols(&source, provenance());
    assert!(matches!(result, Err(RustExtractError::SourceTooLarge)));
}

#[test]
fn rejects_unsafe_provenance() {
    let mut source = provenance();
    source.relative_path = "../outside.rs".into();
    let result = extract_rust_symbols(b"pub fn safe() {}", source);
    assert!(matches!(
        result,
        Err(RustExtractError::InvalidProvenance(_))
    ));
}

#[test]
fn rejects_symbol_output_overflow_instead_of_silently_truncating() {
    let mut source = String::new();
    for index in 0..10_001 {
        source.push_str(&format!("fn symbol_{index}() {{}}\n"));
    }
    let result = extract_rust_symbols(source.as_bytes(), provenance());
    assert!(matches!(result, Err(RustExtractError::TooManySymbols)));
}
#[test]
fn normalizes_generic_impl_owners_to_named_type_paths() {
    let source = br#"
        struct Container<T>(T);
        impl<T> Container<T> {
            fn unwrap(self) {}
        }
    "#;

    let symbols = extract_rust_symbols(source, provenance()).unwrap();
    assert!(symbols
        .iter()
        .any(|item| item.qualified_name == "Container::unwrap"));
}

#[test]
fn skips_impl_blocks_with_non_path_self_types() {
    let source = br#"
        trait Marker {}
        impl Marker for &'static str {}
    "#;

    let symbols = extract_rust_symbols(source, provenance()).unwrap();
    assert!(!symbols
        .iter()
        .any(|item| item.qualified_name.contains("::")));
}
