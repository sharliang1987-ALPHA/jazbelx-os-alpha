use alpha_memory_policy::knowledge::{
    CandidateError, RelationCandidate, RelationKind, SourceProvenance, SymbolCandidate, SymbolKind,
    Visibility,
};

fn provenance() -> SourceProvenance {
    SourceProvenance {
        project_id: "jazbelx-os-alpha".into(),
        source_root_id: "root-alpha".into(),
        relative_path: "src/memory.rs".into(),
        source_commit: Some("0123456789abcdef0123456789abcdef01234567".into()),
        extractor: "rust-ast".into(),
        extractor_version: "0.1.0".into(),
        language: "rust".into(),
    }
}

fn symbol() -> SymbolCandidate {
    SymbolCandidate {
        provenance: provenance(),
        kind: SymbolKind::Function,
        qualified_name: "memory::ConsentPolicy::grant_root".into(),
        line_start: 10,
        line_end: 24,
        visibility: Visibility::Public,
        declaration_fingerprint: "a".repeat(64),
    }
}

#[test]
fn accepts_minimal_structural_symbol_metadata() {
    assert!(symbol().validate().is_ok());
}

#[test]
fn rejects_source_snippets_and_signature_text_as_identifiers() {
    let mut candidate = symbol();
    candidate.qualified_name = "fn grant_root(path: &str)".into();
    assert_eq!(candidate.validate(), Err(CandidateError::InvalidIdentifier));
}

#[test]
fn rejects_absolute_and_parent_traversal_paths() {
    let mut candidate = symbol();
    candidate.provenance.relative_path = "/home/user/project/src/lib.rs".into();
    assert_eq!(
        candidate.validate(),
        Err(CandidateError::InvalidRelativePath)
    );

    let mut candidate = symbol();
    candidate.provenance.relative_path = "src/../../secrets.rs".into();
    assert_eq!(
        candidate.validate(),
        Err(CandidateError::InvalidRelativePath)
    );
}

#[test]
fn rejects_secret_like_identifiers() {
    let mut candidate = symbol();
    candidate.qualified_name = "ghp_example".into();
    assert_eq!(
        candidate.validate(),
        Err(CandidateError::SecretLikeMetadata)
    );
}

#[test]
fn rejects_invalid_fingerprints_and_line_ranges() {
    let mut candidate = symbol();
    candidate.declaration_fingerprint = "not-a-digest".into();
    assert_eq!(
        candidate.validate(),
        Err(CandidateError::InvalidFingerprint)
    );

    let mut candidate = symbol();
    candidate.line_start = 30;
    candidate.line_end = 29;
    assert_eq!(candidate.validate(), Err(CandidateError::InvalidLineRange));
}

#[test]
fn accepts_bounded_relation_and_rejects_invalid_confidence() {
    let relation = RelationCandidate {
        provenance: provenance(),
        kind: RelationKind::Calls,
        source_qualified_name: "memory::run".into(),
        target_qualified_name: "memory::ConsentPolicy::grant_root".into(),
        confidence: 0.95,
    };
    assert!(relation.validate().is_ok());

    let mut invalid = relation;
    invalid.confidence = f32::NAN;
    assert_eq!(invalid.validate(), Err(CandidateError::InvalidConfidence));
}
