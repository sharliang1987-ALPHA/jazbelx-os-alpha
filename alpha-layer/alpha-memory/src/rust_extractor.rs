//! Bounded, in-memory Rust syntax extraction.
//!
//! The adapter parses source bytes but emits only sanitized symbol metadata.
//! It never executes project code and never returns source excerpts or ASTs.

use crate::contains_secret_marker;
use crate::knowledge::{
    CandidateError, RelationCandidate, RelationKind, SourceProvenance, SymbolCandidate, SymbolKind,
    Visibility,
};
use quote::ToTokens;
use sha2::{Digest, Sha256};
use std::fmt;
use syn::spanned::Spanned;
use syn::visit::{self, Visit};

pub const MAX_RUST_SOURCE_BYTES: usize = 512 * 1024;
pub const MAX_RUST_SYMBOLS: usize = 10_000;
pub const MAX_RUST_SYNTAX_DEPTH: usize = 128;

#[derive(Debug)]
pub enum RustExtractError {
    SourceTooLarge,
    InvalidUtf8,
    Parse(String),
    InvalidProvenance(CandidateError),
    TooManySymbols,
    SyntaxTooDeep,
}

impl fmt::Display for RustExtractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::SourceTooLarge => write!(f, "Rust source exceeds parser byte limit"),
            Self::InvalidUtf8 => write!(f, "Rust source is not valid UTF-8"),
            Self::Parse(_) => write!(f, "Rust source could not be parsed"),
            Self::InvalidProvenance(error) => write!(f, "invalid source provenance: {error}"),
            Self::TooManySymbols => write!(f, "Rust source exceeds symbol output limit"),
            Self::SyntaxTooDeep => write!(f, "Rust source exceeds syntax nesting limit"),
        }
    }
}

impl std::error::Error for RustExtractError {}

/// Parse one bounded Rust source snapshot and emit validated structural symbols.
pub fn extract_rust_symbols(
    source: &[u8],
    provenance: SourceProvenance,
) -> Result<Vec<SymbolCandidate>, RustExtractError> {
    if source.len() > MAX_RUST_SOURCE_BYTES {
        return Err(RustExtractError::SourceTooLarge);
    }
    if contains_secret_marker(source) {
        return Err(RustExtractError::Parse("sensitive content marker".into()));
    }
    std::str::from_utf8(source).map_err(|_| RustExtractError::InvalidUtf8)?;
    check_syntax_depth(source)?;
    provenance
        .validate()
        .map_err(RustExtractError::InvalidProvenance)?;

    let syntax = syn::parse_file(std::str::from_utf8(source).expect("UTF-8 validated"))
        .map_err(|_| RustExtractError::Parse("syntax error".into()))?;

    let mut visitor = RustSymbolVisitor {
        provenance,
        scope: Vec::new(),
        symbols: Vec::new(),
        exceeded_limit: false,
    };
    visitor.visit_file(&syntax);
    if visitor.exceeded_limit {
        return Err(RustExtractError::TooManySymbols);
    }
    visitor.symbols.sort_by(|a, b| {
        (a.line_start, &a.qualified_name, a.kind as u8).cmp(&(
            b.line_start,
            &b.qualified_name,
            b.kind as u8,
        ))
    });
    Ok(visitor.symbols)
}

/// Conservative lexical preflight to keep deeply nested input away from the recursive AST parser.
fn check_syntax_depth(source: &[u8]) -> Result<(), RustExtractError> {
    let mut index = 0usize;
    let mut depth = 0usize;
    let mut block_comment_depth = 0usize;
    while index < source.len() {
        if block_comment_depth > 0 {
            if source.get(index..index + 2) == Some(b"/*") {
                block_comment_depth += 1;
                index += 2;
            } else if source.get(index..index + 2) == Some(b"*/") {
                block_comment_depth -= 1;
                index += 2;
            } else {
                index += 1;
            }
            continue;
        }
        if source.get(index..index + 2) == Some(b"//") {
            while index < source.len() && source[index] != b'\n' {
                index += 1;
            }
            continue;
        }
        if source.get(index..index + 2) == Some(b"/*") {
            block_comment_depth = 1;
            index += 2;
            continue;
        }
        let raw_start = if source[index] == b'r' {
            Some(index)
        } else if source.get(index..index + 2) == Some(b"br") {
            Some(index + 1)
        } else {
            None
        };
        if let Some(start) = raw_start {
            let mut quote = start + 1;
            while quote < source.len() && source[quote] == b'#' {
                quote += 1;
            }
            if quote < source.len() && source[quote] == b'"' {
                let hashes = quote - start - 1;
                index = quote + 1;
                while index < source.len() {
                    if source[index] == b'"'
                        && source.get(index + 1..index + 1 + hashes)
                            == Some(&source[start + 1..start + 1 + hashes])
                    {
                        index += hashes + 1;
                        break;
                    }
                    index += 1;
                }
                continue;
            }
        }
        if source[index] == b'"' || (source[index] == b'b' && source.get(index + 1) == Some(&b'"'))
        {
            if source[index] == b'b' {
                index += 1;
            }
            index += 1;
            while index < source.len() {
                if source[index] == b'\\' {
                    index = (index + 2).min(source.len());
                } else if source[index] == b'"' {
                    index += 1;
                    break;
                } else {
                    index += 1;
                }
            }
            continue;
        }
        match source[index] {
            b'(' | b'[' | b'{' => {
                depth += 1;
                if depth > MAX_RUST_SYNTAX_DEPTH {
                    return Err(RustExtractError::SyntaxTooDeep);
                }
            }
            b')' | b']' | b'}' => depth = depth.saturating_sub(1),
            _ => {}
        }
        index += 1;
    }
    Ok(())
}

struct RustSymbolVisitor {
    provenance: SourceProvenance,
    scope: Vec<String>,
    symbols: Vec<SymbolCandidate>,
    exceeded_limit: bool,
}

impl RustSymbolVisitor {
    fn qualified(&self, name: &str) -> String {
        let mut parts = self.scope.clone();
        parts.push(name.to_owned());
        parts.join("::")
    }

    fn emit(
        &mut self,
        name: &str,
        kind: SymbolKind,
        visibility: Visibility,
        tokens: String,
        span: proc_macro2::Span,
    ) {
        if self.symbols.len() >= MAX_RUST_SYMBOLS {
            self.exceeded_limit = true;
            return;
        }
        let start = span.start().line as u32;
        let end = span.end().line as u32;
        let qualified_name = self.qualified(name);
        let mut digest = Sha256::new();
        digest.update(kind_label(kind).as_bytes());
        digest.update([0]);
        digest.update(tokens.as_bytes());
        let declaration_fingerprint = format!("{:x}", digest.finalize());
        let candidate = SymbolCandidate {
            provenance: self.provenance.clone(),
            kind,
            qualified_name,
            line_start: start.max(1),
            line_end: end.max(start).max(1),
            visibility,
            declaration_fingerprint,
        };
        if candidate.validate().is_ok() {
            self.symbols.push(candidate);
        }
    }
}

fn visibility(value: &syn::Visibility) -> Visibility {
    match value {
        syn::Visibility::Public(_) => Visibility::Public,
        syn::Visibility::Restricted(_) => Visibility::Restricted,
        syn::Visibility::Inherited => Visibility::Private,
    }
}

fn kind_label(kind: SymbolKind) -> &'static str {
    match kind {
        SymbolKind::Module => "module",
        SymbolKind::Type => "type",
        SymbolKind::Trait => "trait",
        SymbolKind::Enum => "enum",
        SymbolKind::Function => "function",
        SymbolKind::Method => "method",
        SymbolKind::Constructor => "constructor",
        SymbolKind::Constant => "constant",
        SymbolKind::Static => "static",
        _ => "other",
    }
}

impl<'ast> Visit<'ast> for RustSymbolVisitor {
    fn visit_item_mod(&mut self, node: &'ast syn::ItemMod) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Module,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
        if let Some((_, items)) = &node.content {
            self.scope.push(node.ident.to_string());
            for item in items {
                self.visit_item(item);
            }
            self.scope.pop();
        }
    }

    fn visit_item_fn(&mut self, node: &'ast syn::ItemFn) {
        self.emit(
            &node.sig.ident.to_string(),
            SymbolKind::Function,
            visibility(&node.vis),
            node.sig.to_token_stream().to_string(),
            node.span(),
        );
        visit::visit_item_fn(self, node);
    }

    fn visit_item_struct(&mut self, node: &'ast syn::ItemStruct) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Type,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
    }

    fn visit_item_enum(&mut self, node: &'ast syn::ItemEnum) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Enum,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
    }

    fn visit_item_trait(&mut self, node: &'ast syn::ItemTrait) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Trait,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
        self.scope.push(node.ident.to_string());
        for item in &node.items {
            if let syn::TraitItem::Fn(method) = item {
                self.emit(
                    &method.sig.ident.to_string(),
                    SymbolKind::Method,
                    Visibility::Unknown,
                    method.sig.to_token_stream().to_string(),
                    method.span(),
                );
            }
        }
        self.scope.pop();
    }

    fn visit_item_type(&mut self, node: &'ast syn::ItemType) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Type,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
    }

    fn visit_item_const(&mut self, node: &'ast syn::ItemConst) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Constant,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
    }

    fn visit_item_static(&mut self, node: &'ast syn::ItemStatic) {
        self.emit(
            &node.ident.to_string(),
            SymbolKind::Static,
            visibility(&node.vis),
            node.to_token_stream().to_string(),
            node.span(),
        );
    }

    fn visit_item_impl(&mut self, node: &'ast syn::ItemImpl) {
        // Only named type paths can become stable owner identifiers. References,
        // tuples, trait objects and other arbitrary type expressions are skipped.
        // Generic arguments are intentionally omitted: Foo<T> is still owned by Foo.
        let syn::Type::Path(owner_type) = node.self_ty.as_ref() else {
            return;
        };
        if owner_type.qself.is_some() {
            return;
        }
        let owner = owner_type
            .path
            .segments
            .iter()
            .map(|segment| segment.ident.to_string())
            .collect::<Vec<_>>()
            .join("::");
        if owner.is_empty() {
            return;
        }

        self.scope.push(owner);
        for item in &node.items {
            if let syn::ImplItem::Fn(method) = item {
                self.emit(
                    &method.sig.ident.to_string(),
                    SymbolKind::Method,
                    visibility(&method.vis),
                    method.sig.to_token_stream().to_string(),
                    method.span(),
                );
            }
        }
        self.scope.pop();
    }
}

/// Extract statically declared Rust imports. Wildcard imports are skipped because
/// they do not identify a bounded target symbol.
pub fn extract_rust_imports(
    source: &[u8],
    provenance: SourceProvenance,
) -> Result<Vec<RelationCandidate>, RustExtractError> {
    if source.len() > MAX_RUST_SOURCE_BYTES {
        return Err(RustExtractError::SourceTooLarge);
    }
    if contains_secret_marker(source) {
        return Err(RustExtractError::Parse("sensitive content marker".into()));
    }
    let source_text = std::str::from_utf8(source).map_err(|_| RustExtractError::InvalidUtf8)?;
    check_syntax_depth(source)?;
    provenance
        .validate()
        .map_err(RustExtractError::InvalidProvenance)?;
    let syntax =
        syn::parse_file(source_text).map_err(|_| RustExtractError::Parse("syntax error".into()))?;
    let mut visitor = RustImportVisitor {
        provenance,
        scope: Vec::new(),
        relations: Vec::new(),
        exceeded_limit: false,
    };
    visitor.visit_file(&syntax);
    if visitor.exceeded_limit {
        return Err(RustExtractError::TooManySymbols);
    }
    visitor.relations.sort_by(|a, b| {
        (&a.source_qualified_name, &a.target_qualified_name)
            .cmp(&(&b.source_qualified_name, &b.target_qualified_name))
    });
    visitor.relations.dedup_by(|a, b| {
        a.source_qualified_name == b.source_qualified_name
            && a.target_qualified_name == b.target_qualified_name
    });
    Ok(visitor.relations)
}

struct RustImportVisitor {
    provenance: SourceProvenance,
    scope: Vec<String>,
    relations: Vec<RelationCandidate>,
    exceeded_limit: bool,
}

impl RustImportVisitor {
    fn source_name(&self) -> String {
        if self.scope.is_empty() {
            "crate".to_owned()
        } else {
            self.scope.join("::")
        }
    }

    fn add_import(&mut self, target: String) {
        if target.is_empty() {
            return;
        }
        if self.relations.len() >= MAX_RUST_SYMBOLS {
            self.exceeded_limit = true;
            return;
        }
        let relation = RelationCandidate {
            provenance: self.provenance.clone(),
            kind: RelationKind::Imports,
            source_qualified_name: self.source_name(),
            target_qualified_name: target,
            confidence: 1.0,
        };
        if relation.validate().is_ok() {
            self.relations.push(relation);
        }
    }

    fn visit_use_tree(&mut self, prefix: &str, tree: &syn::UseTree) {
        match tree {
            syn::UseTree::Path(path) => {
                let next = if prefix.is_empty() {
                    path.ident.to_string()
                } else {
                    format!("{prefix}::{}", path.ident)
                };
                self.visit_use_tree(&next, &path.tree);
            }
            syn::UseTree::Name(name) => {
                let target = if prefix.is_empty() {
                    name.ident.to_string()
                } else {
                    format!("{prefix}::{}", name.ident)
                };
                self.add_import(target);
            }
            syn::UseTree::Rename(rename) => {
                let target = if prefix.is_empty() {
                    rename.ident.to_string()
                } else {
                    format!("{prefix}::{}", rename.ident)
                };
                self.add_import(target);
            }
            syn::UseTree::Group(group) => {
                for item in &group.items {
                    self.visit_use_tree(prefix, item);
                }
            }
            syn::UseTree::Glob(_) => {}
        }
    }
}

impl<'ast> Visit<'ast> for RustImportVisitor {
    fn visit_item_mod(&mut self, node: &'ast syn::ItemMod) {
        if let Some((_, items)) = &node.content {
            self.scope.push(node.ident.to_string());
            for item in items {
                self.visit_item(item);
            }
            self.scope.pop();
        }
    }

    fn visit_item_use(&mut self, node: &'ast syn::ItemUse) {
        let prefix = node
            .leading_colon
            .as_ref()
            .map(|_| String::new())
            .unwrap_or_default();
        self.visit_use_tree(&prefix, &node.tree);
    }
}
