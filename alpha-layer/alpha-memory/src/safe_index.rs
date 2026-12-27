//! Bounded, fail-closed filesystem traversal for ALPHA MEMORY.
//!
//! This module deliberately does not persist source text. It only reports
//! metadata for files that passed the consent policy and secret-content guard.
//! Symbol extraction and knowledge persistence are separate, later stages.

use crate::{ConsentPolicy, PolicyError};
use ignore::WalkBuilder;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

pub const DEFAULT_MAX_FILES: usize = 5_000;
pub const DEFAULT_MAX_TOTAL_BYTES: u64 = 32 * 1024 * 1024;
pub const DEFAULT_MAX_DEPTH: usize = 12;

const EXCLUDED_DIRS: &[&str] = &[
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    ".next",
    ".nuxt",
    ".turbo",
    ".cache",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "target",
    "dist",
    "build",
    "coverage",
    "out",
    "Pods",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".gradle",
    "DerivedData",
    "tmp",
    "temp",
    "logs",
    "secrets",
    "secret",
    "credentials",
    "credential",
    ".ssh",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".gnupg",
];

const ALLOWED_EXTENSIONS: &[&str] = &[
    "rs", "toml", "md", "mdx", "txt", "json", "yaml", "yml", "ts", "tsx", "js", "jsx", "mjs",
    "cjs", "py", "go", "java", "kt", "kts", "cs", "cpp", "c", "h", "hpp", "dart", "gd", "sql",
    "html", "css", "scss", "sh", "ps1", "bat", "xml",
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

    /// Prepare a detached indexing session. Move the returned policy and
    /// signal into a worker; the store borrow ends before scanning, so the
    /// owner can revoke consent concurrently.
    pub fn prepare_store_scan(
        &self,
        store: &crate::store::MemoryStore,
    ) -> Result<(ConsentPolicy, Arc<AtomicBool>), IndexError> {
        let cancelled = Arc::new(AtomicBool::new(false));
        // Register before policy rehydration. A revoke before registration is
        // observed by active_policy(); a revoke after it signals this worker.
        let root_ids = store
            .active_root_ids()
            .map_err(|error| IndexError::Store(error.to_string()))?;
        for root_id in root_ids {
            store
                .register_cancellation(&root_id, &cancelled)
                .map_err(|error| IndexError::Store(error.to_string()))?;
        }
        let policy = store
            .active_policy()
            .map_err(|error| IndexError::Store(error.to_string()))?;
        Ok((policy, cancelled))
    }

    /// Convenience path for synchronous scans. Concurrent callers should use
    /// prepare_store_scan(), then move the detached session into their worker.
    pub fn scan_store(&self, store: &crate::store::MemoryStore) -> Result<IndexReport, IndexError> {
        let (policy, cancelled) = self.prepare_store_scan(store)?;
        self.scan(&policy, cancelled)
    }

    /// Scan approved roots with standard .gitignore/.ignore/.git/info/exclude
    /// handling. Every candidate is opened through the consent policy; source
    /// bytes are discarded and never persisted by this traversal stage.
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

            let mut walker = WalkBuilder::new(root);
            walker
                .hidden(true)
                .git_ignore(true)
                .git_exclude(true)
                .ignore(true)
                .parents(true)
                .follow_links(false)
                .max_depth(Some(self.limits.max_depth + 1))
                .filter_entry(|entry| {
                    if entry.depth() == 0 {
                        return true;
                    }
                    if let Some(kind) = entry.file_type() {
                        if kind.is_symlink() {
                            return false;
                        }
                        if kind.is_dir() {
                            let name = entry.file_name().to_string_lossy().to_ascii_lowercase();
                            return !is_excluded_directory(&name);
                        }
                    }
                    true
                });

            for result in walker.build() {
                if cancelled.load(Ordering::Acquire) {
                    report.cancelled = true;
                    break;
                }
                if report.files_accepted.len() >= self.limits.max_files
                    || report.bytes_examined >= self.limits.max_total_bytes
                {
                    report.limit_reached = true;
                    break;
                }

                let entry = match result {
                    Ok(entry) => entry,
                    Err(_) => {
                        report.files_rejected += 1;
                        continue;
                    }
                };

                // The walker emits the approved root itself at depth zero.
                if entry.depth() == 0 {
                    continue;
                }

                let path = entry.path();
                let kind = match entry.file_type() {
                    Some(kind) => kind,
                    None => {
                        report.files_rejected += 1;
                        continue;
                    }
                };
                if kind.is_symlink() || !kind.is_file() || !is_candidate_extension(path) {
                    continue;
                }

                match policy.read_authorized_file_snapshot(path) {
                    Ok(snapshot) => {
                        // Revocation may occur during the bounded read. Never
                        // accept metadata after the worker has been signalled.
                        if cancelled.load(Ordering::Acquire) {
                            report.cancelled = true;
                            break;
                        }
                        let remaining = self
                            .limits
                            .max_total_bytes
                            .saturating_sub(report.bytes_examined);
                        if snapshot.size_bytes > remaining {
                            report.limit_reached = true;
                            break;
                        }

                        // Source bytes are intentionally dropped here. Every
                        // reported field comes from the descriptor-verified
                        // snapshot, never from pre-read path metadata.
                        let metadata = SafeFileMetadata {
                            canonical_path: snapshot.canonical_path,
                            size_bytes: snapshot.size_bytes,
                            modified_unix_seconds: snapshot.modified_unix_seconds,
                        };
                        report.bytes_examined =
                            report.bytes_examined.saturating_add(metadata.size_bytes);

                        // Close the revocation window immediately before the
                        // report mutation; no accepted entry after cancellation.
                        if cancelled.load(Ordering::Acquire) {
                            report.cancelled = true;
                            break;
                        }
                        report.files_accepted.push(metadata);
                    }
                    Err(_) => report.files_rejected += 1,
                }
            }

            if report.cancelled || report.limit_reached {
                break;
            }
        }

        Ok(report)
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
            "alpha-memory-indexer-{}-{label}",
            std::process::id()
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
        let denied = indexer
            .scan(&policy, Arc::new(AtomicBool::new(false)))
            .unwrap();
        assert!(denied.files_accepted.is_empty());

        let mut approved = ConsentPolicy::new();
        approved.grant_root(&root).unwrap();
        let report = indexer
            .scan(&approved, Arc::new(AtomicBool::new(false)))
            .unwrap();
        assert_eq!(report.files_accepted.len(), 1);
        assert_eq!(report.files_accepted[0].size_bytes, 12);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn honors_root_and_nested_gitignore_rules() {
        let root = temp_dir("gitignore");
        // Git exclude rules apply to untracked files inside a repository.
        fs::create_dir_all(root.join(".git")).unwrap();
        fs::write(root.join(".gitignore"), "ignored.rs\nprivate/\n").unwrap();
        fs::write(root.join("kept.rs"), "fn kept() {}").unwrap();
        fs::write(root.join("ignored.rs"), "fn ignored() {}").unwrap();
        fs::create_dir_all(root.join("private")).unwrap();
        fs::write(root.join("private/hidden.rs"), "fn hidden() {}").unwrap();
        fs::create_dir_all(root.join("nested")).unwrap();
        fs::write(root.join("nested/.gitignore"), "*.ts\n").unwrap();
        fs::write(root.join("nested/kept.tsx"), "export {};").unwrap();
        fs::write(root.join("nested/ignored.ts"), "export {};").unwrap();

        let mut policy = ConsentPolicy::new();
        policy.grant_root(&root).unwrap();
        let report = SafeIndexer::default()
            .scan(&policy, Arc::new(AtomicBool::new(false)))
            .unwrap();
        let names: Vec<_> = report
            .files_accepted
            .iter()
            .filter_map(|file| {
                file.canonical_path
                    .file_name()
                    .and_then(|name| name.to_str())
            })
            .collect();

        assert!(names.contains(&"kept.rs"));
        assert!(names.contains(&"kept.tsx"));
        assert!(!names.contains(&"ignored.rs"));
        assert!(!names.contains(&"hidden.rs"));
        assert!(!names.contains(&"ignored.ts"));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn prepared_store_session_is_signalled_when_consent_is_revoked() {
        let root = temp_dir("revocation-session");
        fs::write(root.join("main.rs"), "fn main() {}").unwrap();
        let mut store = crate::store::MemoryStore::in_memory().unwrap();
        store
            .create_project_for_principal("p1", "Project", "owner", "now")
            .unwrap();
        store.grant_root("p1", "root1", &root, "now").unwrap();

        let indexer = SafeIndexer::default();
        let (_policy, cancelled) = indexer.prepare_store_scan(&store).unwrap();
        assert!(!cancelled.load(Ordering::Acquire));
        store.revoke_root("root1", "later").unwrap();
        assert!(cancelled.load(Ordering::Acquire));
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
        })
        .unwrap();
        let report = indexer
            .scan(&policy, Arc::new(AtomicBool::new(false)))
            .unwrap();
        assert_eq!(report.files_accepted.len(), 2);
        assert!(report.limit_reached);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn secret_files_are_rejected_and_never_reported() {
        let root = temp_dir("guard");
        fs::write(root.join("safe.rs"), "fn safe() {}").unwrap();
        fs::write(root.join(".env"), "TOKEN=private").unwrap();
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&root).unwrap();
        let report = SafeIndexer::default()
            .scan(&policy, Arc::new(AtomicBool::new(false)))
            .unwrap();
        assert_eq!(report.files_accepted.len(), 1);
        assert!(!report.files_accepted.iter().any(|file| file
            .canonical_path
            .file_name()
            .is_some_and(|name| name == ".env")));
        fs::remove_dir_all(root).unwrap();
    }
}
