//! Bounded, fail-closed filesystem traversal for ALPHA MEMORY.
//!
//! This module deliberately does not persist source text. It only reports
//! metadata for files that passed the consent policy and secret-content guard.
//! Symbol extraction and knowledge persistence are separate, later stages.

use crate::{ConsentPolicy, PolicyError};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::UNIX_EPOCH;

pub const DEFAULT_MAX_FILES: usize = 5_000;
pub const DEFAULT_MAX_TOTAL_BYTES: u64 = 32 * 1024 * 1024;
pub const DEFAULT_MAX_DEPTH: usize = 12;

const EXCLUDED_DIRS: &[&str] = &[
    ".git", ".hg", ".svn", ".idea", ".vscode", ".next", ".nuxt",
    ".turbo", ".cache", ".venv", "venv", "node_modules", "vendor",
    "target", "dist", "build", "coverage", "out", "Pods",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".gradle",
    "DerivedData", "tmp", "temp", "logs", "secrets", "secret",
    "credentials", "credential", ".ssh", ".aws", ".azure", ".kube",
    ".docker", ".gnupg",
];

const ALLOWED_EXTENSIONS: &[&str] = &[
    "rs", "toml", "md", "mdx", "txt", "json", "yaml", "yml",
    "ts", "tsx", "js", "jsx", "mjs", "cjs", "py", "go", "java",
    "kt", "kts", "cs", "cpp", "c", "h", "hpp", "dart", "gd",
    "sql", "html", "css", "scss", "sh", "ps1", "bat", "xml",
];

#[derive(Debug, Clone)]
pub struct IndexLimits {
    pub max_files: usize,
    pub max_total_bytes: u64,
    pub max_depth: usize,
}

impl Default for IndexLimits {
    fn default() -> Self {
        Self {
            max_files: DEFAULT_MAX_FILES,
            max_total_bytes: DEFAULT_MAX_TOTAL_BYTES,
            max_depth: DEFAULT_MAX_DEPTH,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SafeFileMetadata {
    pub canonical_path: PathBuf,
    pub size_bytes: u64,
    pub modified_unix_seconds: Option<u64>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct IndexReport {
    pub files_accepted: Vec<SafeFileMetadata>,
    pub files_rejected: usize,
    pub directories_skipped: usize,
    pub bytes_examined: u64,
    pub cancelled: bool,
    pub limit_reached: bool,
}

#[derive(Debug)]
pub enum IndexError {
    Policy(PolicyError),
    Store(String),
    InvalidLimits,
}

impl std::fmt::Display for IndexError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Policy(error) => write!(f, "consent policy error: {error}"),
            Self::Store(error) => write!(f, "memory store error: {error}"),
            Self::InvalidLimits => write!(f, "index limits must be greater than zero"),
        }
    }
}

impl std::error::Error for IndexError {}

impl From<PolicyError> for IndexError {
    fn from(value: PolicyError) -> Self {
        Self::Policy(value)
    }
}

pub struct SafeIndexer {
    limits: IndexLimits,
}

impl Default for SafeIndexer {
    fn default() -> Self {
        Self::new(IndexLimits::default()).expect("default limits are valid")
    }
}

impl SafeIndexer {
    pub fn new(limits: IndexLimits) -> Result<Self, IndexError> {
        if limits.max_files == 0 || limits.max_total_bytes == 0 || limits.max_depth == 0 {
            return Err(IndexError::InvalidLimits);
        }
        Ok(Self { limits })
    }

    /// Rehydrate permissions from persistent storage before traversing anything.
    pub fn scan_store(
        &self,
        store: &crate::store::MemoryStore,
        cancelled: Arc<AtomicBool>,
    ) -> Result<IndexReport, IndexError> {
        let policy = store.active_policy()
            .map_err(|error| IndexError::Store(error.to_string()))?;
        self.scan(&policy, cancelled)
    }

    /// Scan only roots present in the explicitly approved in-memory policy.
    /// Every candidate is opened through read_authorized_file; no direct fs::read
    /// is used for candidate content. Cancellation is checked between entries.
    pub fn scan(
        &self,
        policy: &ConsentPolicy,
        cancelled: Arc<AtomicBool>,
    ) -> Result<IndexReport, IndexError> {
        let mut report = IndexReport::default();
        for root in policy.approved_roots() {
            if cancelled.load(Ordering::Acquire) {
                report.cancelled = true;
                break;
            }
            self.visit(root, 0, policy, &cancelled, &mut report)?;
            if report.cancelled || report.limit_reached {
                break;
            }
        }
        Ok(report)
    }

    fn visit(
        &self,
        directory: &Path,
        depth: usize,
        policy: &ConsentPolicy,
        cancelled: &Arc<AtomicBool>,
        report: &mut IndexReport,
    ) -> Result<(), IndexError> {
        if cancelled.load(Ordering::Acquire) {
            report.cancelled = true;
            return Ok(());
        }
        if depth > self.limits.max_depth {
            report.directories_skipped += 1;
            return Ok(());
        }

        let entries = match fs::read_dir(directory) {
            Ok(entries) => entries,
            Err(_) => {
                report.directories_skipped += 1;
                return Ok(());
            }
        };

        for entry in entries {
            if cancelled.load(Ordering::Acquire) {
                report.cancelled = true;
                return Ok(());
            }
            if report.files_accepted.len() >= self.limits.max_files
                || report.bytes_examined >= self.limits.max_total_bytes
            {
                report.limit_reached = true;
                return Ok(());
            }

            let entry = match entry {
                Ok(entry) => entry,
                Err(_) => {
                    report.files_rejected += 1;
                    continue;
                }
            };
            let path = entry.path();
            let name = entry.file_name().to_string_lossy().to_ascii_lowercase();
            let metadata = match fs::symlink_metadata(&path) {
                Ok(metadata) => metadata,
                Err(_) => {
                    report.files_rejected += 1;
                    continue;
                }
            };

            // Never follow directory or file symlinks.
            if metadata.file_type().is_symlink() {
                report.files_rejected += 1;
                continue;
            }

            if metadata.is_dir() {
                if is_excluded_directory(&name) || depth == self.limits.max_depth {
                    report.directories_skipped += 1;
                    continue;
                }
                self.visit(&path, depth + 1, policy, cancelled, report)?;
                if report.cancelled || report.limit_reached {
                    return Ok(());
                }
                continue;
            }

            if !metadata.is_file() || !is_candidate_extension(&path) {
                continue;
            }

            let remaining = self.limits.max_total_bytes.saturating_sub(report.bytes_examined);
            if metadata.len() > remaining {
                report.limit_reached = true;
                return Ok(());
            }

            match policy.read_authorized_file(&path) {
                Ok(_safe_bytes) => {
                    // Source bytes are intentionally dropped here. A later
                    // extractor may consume them only within this policy layer.
                    report.bytes_examined = report.bytes_examined.saturating_add(metadata.len());
                    report.files_accepted.push(SafeFileMetadata {
                        canonical_path: fs::canonicalize(&path).map_err(|_| {
                            IndexError::Policy(PolicyError::InvalidPath)
                        })?,
                        size_bytes: metadata.len(),
                        modified_unix_seconds: metadata.modified().ok()
                            .and_then(|time| time.duration_since(UNIX_EPOCH).ok())
                            .map(|duration| duration.as_secs()),
                    });
                }
                Err(_) => report.files_rejected += 1,
            }
        }
        Ok(())
    }
}

fn is_excluded_directory(name: &str) -> bool {
    name.starts_with(".") || EXCLUDED_DIRS.contains(&name)
}

fn is_candidate_extension(path: &Path) -> bool {
    path.extension()
        .and_then(|extension| extension.to_str())
        .map(|extension| ALLOWED_EXTENSIONS.contains(&extension.to_ascii_lowercase().as_str()))
        .unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::AtomicBool;

    fn temp_dir(label: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!(
            "alpha-memory-indexer-{}-{label}", std::process::id()
        ));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn requires_explicit_consent_and_scans_only_allowlisted_files() {
        let root = temp_dir("allowlist");
        fs::write(root.join("main.rs"), "fn main() {}").unwrap();
        fs::write(root.join("image.png"), "not source").unwrap();
        fs::create_dir_all(root.join("node_modules")).unwrap();
        fs::write(root.join("node_modules/dependency.js"), "ignored").unwrap();

        let policy = ConsentPolicy::new();
        let indexer = SafeIndexer::default();
        let denied = indexer.scan(&policy, Arc::new(AtomicBool::new(false))).unwrap();
        assert!(denied.files_accepted.is_empty());

        let mut approved = ConsentPolicy::new();
        approved.grant_root(&root).unwrap();
        let report = indexer.scan(&approved, Arc::new(AtomicBool::new(false))).unwrap();
        assert_eq!(report.files_accepted.len(), 1);
        assert_eq!(report.files_accepted[0].size_bytes, 12);
        assert!(report.directories_skipped >= 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn cancellation_stops_before_visiting_any_root() {
        let root = temp_dir("cancel");
        fs::write(root.join("main.rs"), "fn main() {}").unwrap();
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&root).unwrap();
        let cancelled = Arc::new(AtomicBool::new(true));
        let report = SafeIndexer::default().scan(&policy, cancelled).unwrap();
        assert!(report.cancelled);
        assert!(report.files_accepted.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn file_count_limit_is_enforced() {
        let root = temp_dir("limit");
        for index in 0..4 {
            fs::write(root.join(format!("file{index}.rs")), "x").unwrap();
        }
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&root).unwrap();
        let indexer = SafeIndexer::new(IndexLimits {
            max_files: 2,
            max_total_bytes: 1024,
            max_depth: 2,
        }).unwrap();
        let report = indexer.scan(&policy, Arc::new(AtomicBool::new(false))).unwrap();
        assert_eq!(report.files_accepted.len(), 2);
        assert!(report.limit_reached);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn secret_files_are_rejected_and_never_reported() {
        let root = temp_dir("secret");
        fs::write(root.join("safe.rs"), "fn safe() {}").unwrap();
        fs::write(root.join(".env"), "TOKEN=private").unwrap();
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&root).unwrap();
        let report = SafeIndexer::default().scan(&policy, Arc::new(AtomicBool::new(false))).unwrap();
        assert_eq!(report.files_accepted.len(), 1);
        assert!(!report.files_accepted.iter().any(|file| file.canonical_path.file_name().is_some_and(|name| name == ".env")));
        fs::remove_dir_all(root).unwrap();
    }
}
