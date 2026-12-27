//! Typed, in-memory structural knowledge candidates.
//!
//! These models intentionally contain identifiers and provenance only. They
//! must never carry source excerpts, comments, string literals, or raw AST data.

use crate::contains_secret_marker;
use std::path::{Component, Path};

const MAX_IDENTIFIER_BYTES: usize = 240;
const MAX_PATH_BYTES: usize = 1024;
const MAX_VERSION_BYTES: usize = 64;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SymbolKind {
    Module,
    Package,
    Namespace,
    Type,
    Trait,
    Interface,
    Enum,
    Function,
    Method,
    Constructor,
    Constant,
    Static,
    Field,
    Property,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Visibility {
    Public,
    Restricted,
    Private,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RelationKind {
    Contains,
    Defines,
    Imports,
    ReferencesModule,
    Calls,
    Implements,
    Extends,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SourceProvenance {
    pub project_id: String,
    pub source_root_id: String,
    /// Normalized path relative to the approved root; never an absolute host path.
    pub relative_path: String,
    pub source_commit: Option<String>,
    pub extractor: String,
    pub extractor_version: String,
    pub language: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct SymbolCandidate {
    pub provenance: SourceProvenance,
    pub kind: SymbolKind,
    /// Identifier path only; signatures, bodies, comments, and literals are forbidden.
    pub qualified_name: String,
    pub line_start: u32,
    pub line_end: u32,
    pub visibility: Visibility,
    /// SHA-256 of a normalized structural declaration, not a source-file hash.
    pub declaration_fingerprint: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct RelationCandidate {
    pub provenance: SourceProvenance,
    pub kind: RelationKind,
    pub source_qualified_name: String,
    pub target_qualified_name: String,
    pub confidence: f32,
}

#[derive(Debug, Clone, PartialEq)]
pub enum CandidateError {
    EmptyField(&'static str),
    FieldTooLong(&'static str),
    InvalidRelativePath,
    InvalidIdentifier,
    InvalidFingerprint,
    InvalidCommit,
    InvalidLineRange,
    InvalidConfidence,
    SecretLikeMetadata,
}

impl std::fmt::Display for CandidateError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "invalid structural knowledge candidate: {self:?}")
    }
}

impl std::error::Error for CandidateError {}

impl SourceProvenance {
    pub fn validate(&self) -> Result<(), CandidateError> {
        bounded_nonempty(&self.project_id, "project_id", 160)?;
        bounded_nonempty(&self.source_root_id, "source_root_id", 160)?;
        bounded_nonempty(&self.relative_path, "relative_path", MAX_PATH_BYTES)?;
        bounded_nonempty(&self.extractor, "extractor", MAX_VERSION_BYTES)?;
        bounded_nonempty(
            &self.extractor_version,
            "extractor_version",
            MAX_VERSION_BYTES,
        )?;
        bounded_nonempty(&self.language, "language", 32)?;

        let path = Path::new(&self.relative_path);
        if path.is_absolute()
            || path
                .components()
                .any(|component| !matches!(component, Component::Normal(_)))
            || self.relative_path.contains('\\')
        {
            return Err(CandidateError::InvalidRelativePath);
        }

        if let Some(commit) = &self.source_commit {
            if !is_hex_digest(commit, &[40, 64]) {
                return Err(CandidateError::InvalidCommit);
            }
        }

        if metadata_has_secret(&[
            &self.project_id,
            &self.source_root_id,
            &self.relative_path,
            &self.extractor,
            &self.extractor_version,
            &self.language,
        ]) {
            return Err(CandidateError::SecretLikeMetadata);
        }
        Ok(())
    }
}

impl SymbolCandidate {
    pub fn validate(&self) -> Result<(), CandidateError> {
        self.provenance.validate()?;
        validate_identifier(&self.qualified_name)?;
        if self.line_start == 0 || self.line_end < self.line_start {
            return Err(CandidateError::InvalidLineRange);
        }
        if !is_hex_digest(&self.declaration_fingerprint, &[64]) {
            return Err(CandidateError::InvalidFingerprint);
        }
        if metadata_has_secret(&[&self.qualified_name]) {
            return Err(CandidateError::SecretLikeMetadata);
        }
        Ok(())
    }
}

impl RelationCandidate {
    pub fn validate(&self) -> Result<(), CandidateError> {
        self.provenance.validate()?;
        validate_identifier(&self.source_qualified_name)?;
        validate_identifier(&self.target_qualified_name)?;
        if !self.confidence.is_finite() || !(0.0..=1.0).contains(&self.confidence) {
            return Err(CandidateError::InvalidConfidence);
        }
        if metadata_has_secret(&[&self.source_qualified_name, &self.target_qualified_name]) {
            return Err(CandidateError::SecretLikeMetadata);
        }
        Ok(())
    }
}

fn bounded_nonempty(value: &str, field: &'static str, max: usize) -> Result<(), CandidateError> {
    if value.trim().is_empty() {
        return Err(CandidateError::EmptyField(field));
    }
    if value.len() > max {
        return Err(CandidateError::FieldTooLong(field));
    }
    if value
        .chars()
        .any(|character| matches!(character, '\n' | '\r' | '\0'))
    {
        return Err(CandidateError::SecretLikeMetadata);
    }
    Ok(())
}

fn validate_identifier(value: &str) -> Result<(), CandidateError> {
    if value.is_empty() {
        return Err(CandidateError::EmptyField("qualified_name"));
    }
    if value.len() > MAX_IDENTIFIER_BYTES {
        return Err(CandidateError::FieldTooLong("qualified_name"));
    }
    // Only identifier segments and language namespace separators are accepted.
    // This excludes signatures, generic arguments, comments, literals and snippets.
    let normalized = value.replace("::", ".");
    let valid = !normalized.contains(':')
        && normalized.split('.').all(|segment| {
            !segment.is_empty()
                && segment
                    .chars()
                    .all(|character| character == '_' || character.is_alphanumeric())
        });
    if !valid {
        return Err(CandidateError::InvalidIdentifier);
    }
    Ok(())
}

fn is_hex_digest(value: &str, lengths: &[usize]) -> bool {
    lengths.contains(&value.len()) && value.bytes().all(|byte| byte.is_ascii_hexdigit())
}

fn metadata_has_secret(values: &[&str]) -> bool {
    values
        .iter()
        .any(|value| contains_secret_marker(value.as_bytes()))
}
