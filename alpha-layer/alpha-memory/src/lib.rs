//! Fail-closed access policy for ALPHA MEMORY.
//!
//! This crate does not index or persist project files. It provides an explicit
//! consent and path-classification boundary, plus a bounded reader for files
//! authorized by that boundary. It is defense in depth, not a complete OS sandbox.

use std::error::Error;
use std::fmt;
use std::fs;
use std::io::{self, BufRead, Read};
use std::path::{Component, Path, PathBuf};

pub mod knowledge;
pub mod rust_extractor;
pub mod safe_index;
mod secure_open;
pub mod store;

pub const DEFAULT_MAX_FILE_BYTES: u64 = 512 * 1024;
pub const MAX_MCP_MESSAGE_BYTES: usize = 1024 * 1024;

/// Read one newline-delimited MCP frame without ever buffering beyond `limit`.
/// Returns `Ok(None)` only when EOF is reached before any bytes are read.
pub fn read_bounded_line<R: BufRead>(reader: &mut R, limit: usize) -> io::Result<Option<String>> {
    let mut bytes = Vec::with_capacity(limit.min(4096));
    loop {
        let available = reader.fill_buf()?;
        if available.is_empty() {
            if bytes.is_empty() {
                return Ok(None);
            }
            break;
        }
        let newline = available.iter().position(|byte| *byte == b'\n');
        let take = newline.unwrap_or(available.len());
        if bytes.len().saturating_add(take) > limit {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "MCP frame exceeds configured byte limit",
            ));
        }
        bytes.extend_from_slice(&available[..take]);
        let consumed = take + usize::from(newline.is_some());
        reader.consume(consumed);
        if newline.is_some() {
            break;
        }
    }
    if bytes.last() == Some(&b'\r') {
        bytes.pop();
    }
    String::from_utf8(bytes)
        .map(Some)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "MCP frame is not valid UTF-8"))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PolicyError {
    NoConsent,
    RelativePath,
    MissingPath,
    NotDirectory,
    OverlyBroadRoot,
    NotFile,
    Symlink,
    OutsideApprovedRoots,
    SensitivePath,
    FileTooLarge { actual: u64, limit: u64 },
    InvalidPath,
    SensitiveContent,
    FileChanged,
}

impl fmt::Display for PolicyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NoConsent => write!(f, "no explicit folder consent has been granted"),
            Self::RelativePath => write!(f, "only absolute paths are accepted"),
            Self::MissingPath => write!(f, "path does not exist"),
            Self::NotDirectory => write!(f, "approved root must be a directory"),
            Self::OverlyBroadRoot => {
                write!(f, "filesystem root cannot be approved as a project folder")
            }
            Self::NotFile => write!(f, "candidate must be a regular file"),
            Self::Symlink => write!(f, "symbolic links are not permitted"),
            Self::OutsideApprovedRoots => write!(f, "path is outside explicitly approved roots"),
            Self::SensitivePath => write!(f, "path matches a protected or secret-bearing location"),
            Self::FileTooLarge { actual, limit } => {
                write!(f, "file size {actual} exceeds the {limit} byte limit")
            }
            Self::InvalidPath => write!(f, "path could not be safely canonicalized"),
            Self::SensitiveContent => write!(f, "file content resembles a secret or credential"),
            Self::FileChanged => write!(f, "file changed while it was being authorized or read"),
        }
    }
}

impl Error for PolicyError {}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ApprovedFile {
    pub canonical_path: PathBuf,
    pub size_bytes: u64,
}

/// Bytes and metadata captured from one verified open-file descriptor.
/// The bytes are transient; callers must apply their own retention policy.
#[derive(Debug)]
pub struct AuthorizedFileSnapshot {
    pub bytes: Vec<u8>,
    pub canonical_path: PathBuf,
    pub size_bytes: u64,
    pub modified_unix_seconds: Option<u64>,
}

/// Explicit consent registry. Empty means deny all.
#[derive(Debug, Clone, Default)]
pub struct ConsentPolicy {
    approved_roots: Vec<PathBuf>,
    max_file_bytes: u64,
}

impl ConsentPolicy {
    pub fn new() -> Self {
        Self {
            approved_roots: Vec::new(),
            max_file_bytes: DEFAULT_MAX_FILE_BYTES,
        }
    }

    pub fn with_max_file_bytes(mut self, limit: u64) -> Self {
        self.max_file_bytes = limit;
        self
    }

    pub fn approved_roots(&self) -> &[PathBuf] {
        &self.approved_roots
    }

    /// Add one root only after an explicit user approval.
    pub fn grant_root(&mut self, root: impl AsRef<Path>) -> Result<PathBuf, PolicyError> {
        let requested = root.as_ref();
        if !requested.is_absolute() {
            return Err(PolicyError::RelativePath);
        }
        reject_symlink_components(requested)?;
        let canonical = fs::canonicalize(requested).map_err(|_| PolicyError::MissingPath)?;
        if canonical.parent().is_none() {
            return Err(PolicyError::OverlyBroadRoot);
        }
        if is_sensitive_path(&canonical) {
            return Err(PolicyError::SensitivePath);
        }
        let metadata = fs::symlink_metadata(&canonical).map_err(|_| PolicyError::MissingPath)?;
        if metadata.file_type().is_symlink() {
            return Err(PolicyError::Symlink);
        }
        if !metadata.is_dir() {
            return Err(PolicyError::NotDirectory);
        }
        if !self.approved_roots.iter().any(|r| r == &canonical) {
            self.approved_roots.push(canonical.clone());
        }
        Ok(canonical)
    }

    /// Revoke every root. Callers must also stop index jobs and purge derived records.
    pub fn revoke_all(&mut self) {
        self.approved_roots.clear();
    }

    pub fn is_authorized_root(&self, root: impl AsRef<Path>) -> bool {
        let Ok(path) = fs::canonicalize(root) else {
            return false;
        };
        self.approved_roots.iter().any(|r| r == &path)
    }

    /// Read one authorized file and return bytes plus metadata from the same
    /// descriptor-verified snapshot. The descriptor remains open throughout
    /// the bounded read; both descriptor and pathname are revalidated after it.
    pub fn read_authorized_file_snapshot(
        &self,
        candidate: impl AsRef<Path>,
    ) -> Result<AuthorizedFileSnapshot, PolicyError> {
        let approved = self.authorize_file(candidate.as_ref())?;
        let root = self
            .approved_roots
            .iter()
            .filter(|root| approved.canonical_path.starts_with(root))
            .max_by_key(|root| root.components().count())
            .ok_or(PolicyError::OutsideApprovedRoots)?;
        let file = secure_open::open_beneath(root, &approved.canonical_path)
            .map_err(|_| PolicyError::FileChanged)?;

        let opened = file.metadata().map_err(|_| PolicyError::FileChanged)?;
        let path_before =
            fs::symlink_metadata(&approved.canonical_path).map_err(|_| PolicyError::FileChanged)?;
        if !opened.is_file()
            || opened.len() > self.max_file_bytes
            || path_before.file_type().is_symlink()
            || !same_file_identity(&opened, &path_before)
        {
            return Err(PolicyError::FileChanged);
        }
        let canonical_before =
            fs::canonicalize(&approved.canonical_path).map_err(|_| PolicyError::FileChanged)?;
        if canonical_before != approved.canonical_path
            || !self
                .approved_roots
                .iter()
                .any(|root| canonical_before.starts_with(root))
            || is_sensitive_path(&canonical_before)
        {
            return Err(PolicyError::FileChanged);
        }

        let mut bytes = Vec::with_capacity(opened.len() as usize);
        (&file)
            .take(self.max_file_bytes.saturating_add(1))
            .read_to_end(&mut bytes)
            .map_err(|_| PolicyError::FileChanged)?;
        if bytes.len() as u64 > self.max_file_bytes {
            return Err(PolicyError::FileTooLarge {
                actual: bytes.len() as u64,
                limit: self.max_file_bytes,
            });
        }

        // Compare the open descriptor itself to detect in-place mutation, then
        // compare the pathname to detect replacement/unlink races.
        let descriptor_after = file.metadata().map_err(|_| PolicyError::FileChanged)?;
        let path_after =
            fs::symlink_metadata(&approved.canonical_path).map_err(|_| PolicyError::FileChanged)?;
        let canonical_after =
            fs::canonicalize(&approved.canonical_path).map_err(|_| PolicyError::FileChanged)?;
        if !same_file_identity(&opened, &descriptor_after)
            || !same_file_identity(&opened, &path_after)
            || path_after.file_type().is_symlink()
            || canonical_after != approved.canonical_path
            || is_sensitive_path(&canonical_after)
            || !self
                .approved_roots
                .iter()
                .any(|root| canonical_after.starts_with(root))
            || opened.len() != bytes.len() as u64
            || descriptor_after.len() != bytes.len() as u64
        {
            return Err(PolicyError::FileChanged);
        }
        if contains_secret_marker(&bytes) {
            return Err(PolicyError::SensitiveContent);
        }

        let modified_unix_seconds = opened
            .modified()
            .ok()
            .and_then(|time| time.duration_since(std::time::UNIX_EPOCH).ok())
            .map(|duration| duration.as_secs());
        Ok(AuthorizedFileSnapshot {
            size_bytes: opened.len(),
            canonical_path: canonical_after,
            modified_unix_seconds,
            bytes,
        })
    }

    /// Compatibility reader. New indexing code should consume the snapshot API.
    pub fn read_authorized_file(
        &self,
        candidate: impl AsRef<Path>,
    ) -> Result<Vec<u8>, PolicyError> {
        self.read_authorized_file_snapshot(candidate)
            .map(|snapshot| snapshot.bytes)
    }

    /// Validate a candidate without opening or reading its contents.
    pub fn authorize_file(&self, candidate: impl AsRef<Path>) -> Result<ApprovedFile, PolicyError> {
        if self.approved_roots.is_empty() {
            return Err(PolicyError::NoConsent);
        }
        let requested = candidate.as_ref();
        if !requested.is_absolute() {
            return Err(PolicyError::RelativePath);
        }
        reject_symlink_components(requested)?;
        if is_sensitive_path(requested) {
            return Err(PolicyError::SensitivePath);
        }
        let canonical = fs::canonicalize(requested).map_err(|_| PolicyError::MissingPath)?;
        if is_sensitive_path(&canonical) {
            return Err(PolicyError::SensitivePath);
        }
        if !self
            .approved_roots
            .iter()
            .any(|root| canonical.starts_with(root))
        {
            return Err(PolicyError::OutsideApprovedRoots);
        }
        let metadata = fs::symlink_metadata(&canonical).map_err(|_| PolicyError::MissingPath)?;
        if metadata.file_type().is_symlink() {
            return Err(PolicyError::Symlink);
        }
        if !metadata.is_file() {
            return Err(PolicyError::NotFile);
        }
        if metadata.len() > self.max_file_bytes {
            return Err(PolicyError::FileTooLarge {
                actual: metadata.len(),
                limit: self.max_file_bytes,
            });
        }
        Ok(ApprovedFile {
            canonical_path: canonical,
            size_bytes: metadata.len(),
        })
    }
}

fn same_file_identity(a: &fs::Metadata, b: &fs::Metadata) -> bool {
    // Identity alone is insufficient: an attacker can rewrite the same inode
    // while a bounded read is in progress. Compare the file version as well.
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        a.dev() == b.dev()
            && a.ino() == b.ino()
            && a.len() == b.len()
            && a.mtime() == b.mtime()
            && a.mtime_nsec() == b.mtime_nsec()
            && a.ctime() == b.ctime()
            && a.ctime_nsec() == b.ctime_nsec()
    }
    #[cfg(not(unix))]
    {
        a.len() == b.len() && a.modified().ok() == b.modified().ok() && a.is_file() == b.is_file()
    }
}

/// Conservative path deny-list. This runs before any file content is read.
pub fn is_sensitive_path(path: &Path) -> bool {
    let parts: Vec<String> = path
        .components()
        .filter_map(|c| match c {
            Component::Normal(v) => Some(v.to_string_lossy().to_ascii_lowercase()),
            _ => None,
        })
        .collect();
    if parts.iter().any(|part| {
        matches!(
            part.as_str(),
            ".ssh"
                | ".aws"
                | ".azure"
                | ".gnupg"
                | ".kube"
                | ".docker"
                | "secrets"
                | "secret"
                | "credentials"
                | "credential"
                | "private"
        )
    }) || parts
        .windows(2)
        .any(|pair| pair[0] == ".config" && pair[1] == "gcloud")
    {
        return true;
    }
    let Some(name) = parts.last() else {
        return true;
    };
    let blocked_names = [
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "authorized_keys",
        "known_hosts",
        "service-account.json",
        "credentials.json",
    ];
    blocked_names.contains(&name.as_str())
        || name.starts_with(".env")
        || name.contains("secret")
        || name.contains("credential")
        || name.ends_with(".pem")
        || name.ends_with(".key")
        || name.ends_with(".p12")
        || name.ends_with(".pfx")
        || name.ends_with(".p8")
        || name.ends_with(".jks")
        || name.ends_with(".keystore")
        || name.ends_with(".der")
}

/// Content guard to run before persistence. It is intentionally conservative;
/// a match means discard/quarantine, never silently index the content.
pub fn contains_secret_marker(bytes: &[u8]) -> bool {
    let text = String::from_utf8_lossy(bytes).to_ascii_lowercase();
    let markers = [
        "-----begin private key-----",
        "-----begin rsa private key-----",
        "-----begin openssh private key-----",
        "ghp_",
        "github_pat_",
        "glpat-",
        "xoxb-",
        "akia",
        "sk_live_",
        "sk_test_",
        "password=",
        "passwd=",
        "client_secret=",
        "api_key=",
        "apikey=",
        "access_token=",
        "refresh_token=",
        "private_key=",
    ];
    markers.iter().any(|marker| text.contains(marker))
}

fn reject_symlink_components(path: &Path) -> Result<(), PolicyError> {
    if !path.is_absolute() {
        return Err(PolicyError::RelativePath);
    }
    let mut cursor = PathBuf::new();
    for component in path.components() {
        cursor.push(component.as_os_str());
        if let Ok(metadata) = fs::symlink_metadata(&cursor) {
            if metadata.file_type().is_symlink() {
                return Err(PolicyError::Symlink);
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::{self, File};
    use std::io::Write;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static NEXT: AtomicUsize = AtomicUsize::new(0);

    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> Self {
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir()
                .join(format!("alpha-memory-policy-{}-{id}", std::process::id()));
            fs::create_dir_all(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[cfg(unix)]
    #[test]
    fn detects_in_place_file_mutation_between_metadata_snapshots() {
        let temp = TempDir::new();
        let file = temp.0.join("mutable.rs");
        fs::write(&file, b"before").unwrap();
        let before = fs::metadata(&file).unwrap();
        // A changed size guarantees a changed file version independent of
        // filesystem timestamp resolution.
        fs::write(&file, b"after-with-more-bytes").unwrap();
        let after = fs::metadata(&file).unwrap();
        assert!(!same_file_identity(&before, &after));
    }

    #[test]
    fn reads_bounded_mcp_lines_and_accepts_crlf() {
        let mut input =
            std::io::Cursor::new([br#"{"jsonrpc":"2.0"}"#.as_slice(), &[13, 10]].concat());
        assert_eq!(
            read_bounded_line(&mut input, 64).unwrap(),
            Some(r#"{"jsonrpc":"2.0"}"#.to_string())
        );
        assert_eq!(read_bounded_line(&mut input, 64).unwrap(), None);
    }

    #[test]
    fn rejects_oversized_mcp_frames_before_unbounded_buffering() {
        let mut input = std::io::Cursor::new(vec![b'x'; 1024]);
        let error = read_bounded_line(&mut input, 32).unwrap_err();
        assert_eq!(error.kind(), std::io::ErrorKind::InvalidData);
    }

    #[test]
    fn rejects_invalid_utf8_mcp_frames() {
        let mut input = std::io::Cursor::new(vec![0xff, 10]);
        let error = read_bounded_line(&mut input, 32).unwrap_err();
        assert_eq!(error.kind(), std::io::ErrorKind::InvalidData);
    }

    #[test]
    fn rejects_filesystem_root_as_approval_scope() {
        #[cfg(unix)]
        {
            let mut policy = ConsentPolicy::new();
            assert_eq!(policy.grant_root("/"), Err(PolicyError::OverlyBroadRoot));
        }
    }

    #[test]
    fn denies_everything_until_explicit_consent() {
        let temp = TempDir::new();
        let file = temp.0.join("main.rs");
        File::create(&file).unwrap();
        let policy = ConsentPolicy::new();
        assert_eq!(policy.authorize_file(file), Err(PolicyError::NoConsent));
    }

    #[test]
    fn allows_only_files_inside_the_approved_root() {
        let temp = TempDir::new();
        let approved = temp.0.join("approved");
        let outside = temp.0.join("outside");
        fs::create_dir_all(&approved).unwrap();
        fs::create_dir_all(&outside).unwrap();
        let allowed_file = approved.join("main.rs");
        let outside_file = outside.join("main.rs");
        File::create(&allowed_file).unwrap();
        File::create(&outside_file).unwrap();

        let mut policy = ConsentPolicy::new();
        policy.grant_root(&approved).unwrap();
        assert!(policy.authorize_file(&allowed_file).is_ok());
        assert_eq!(
            policy.authorize_file(&outside_file),
            Err(PolicyError::OutsideApprovedRoots)
        );
    }

    #[test]
    fn blocks_secret_paths_before_content_is_read() {
        for path in [
            "/home/test/project/.env",
            "/home/test/project/.env.production",
            "/home/test/project/.ssh/id_ed25519",
            "/home/test/project/secrets/config.rs",
            "/home/test/project/token.pem",
            "/home/test/project/client.key",
            "/home/test/project/.npmrc",
            "/home/test/project/.config/gcloud/application_default_credentials.json",
        ] {
            assert!(is_sensitive_path(Path::new(path)), "{path}");
        }
    }

    #[test]
    fn blocks_secret_markers_in_content() {
        assert!(contains_secret_marker(b"API_KEY=abc123"));
        assert!(contains_secret_marker(b"-----BEGIN PRIVATE KEY-----"));
        assert!(contains_secret_marker(b"ghp_example"));
        assert!(!contains_secret_marker(b"fn guardar_partida() {}"));
    }

    #[test]
    fn enforces_file_size_limit() {
        let temp = TempDir::new();
        let file = temp.0.join("large.rs");
        let mut f = File::create(&file).unwrap();
        f.write_all(b"123456789").unwrap();

        let mut policy = ConsentPolicy::new().with_max_file_bytes(4);
        policy.grant_root(&temp.0).unwrap();
        assert!(matches!(
            policy.authorize_file(&file),
            Err(PolicyError::FileTooLarge {
                actual: 9,
                limit: 4
            })
        ));
    }

    #[test]
    fn revocation_clears_all_authorized_roots() {
        let temp = TempDir::new();
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&temp.0).unwrap();
        assert_eq!(policy.approved_roots().len(), 1);
        policy.revoke_all();
        assert!(policy.approved_roots().is_empty());
    }

    #[test]
    fn reads_only_after_explicit_consent_and_returns_safe_content() {
        let temp = TempDir::new();
        let file = temp.0.join("main.rs");
        fs::write(&file, b"fn main() {}").unwrap();
        let mut policy = ConsentPolicy::new();
        assert_eq!(
            policy.read_authorized_file(&file),
            Err(PolicyError::NoConsent)
        );
        policy.grant_root(&temp.0).unwrap();
        assert_eq!(policy.read_authorized_file(&file).unwrap(), b"fn main() {}");
    }

    #[test]
    fn rejects_secret_like_content_before_returning_bytes() {
        let temp = TempDir::new();
        let file = temp.0.join("settings.rs");
        fs::write(&file, b"const API_KEY: &str = \"API_KEY=example-secret\";").unwrap();
        let mut policy = ConsentPolicy::new();
        policy.grant_root(&temp.0).unwrap();
        assert_eq!(
            policy.read_authorized_file(&file),
            Err(PolicyError::SensitiveContent)
        );
    }

    #[cfg(unix)]
    #[test]
    fn rejects_symlinked_candidate() {
        use std::os::unix::fs::symlink;
        let temp = TempDir::new();
        let real = temp.0.join("real.rs");
        let alias = temp.0.join("alias.rs");
        File::create(&real).unwrap();
        symlink(&real, &alias).unwrap();

        let mut policy = ConsentPolicy::new();
        policy.grant_root(&temp.0).unwrap();
        assert_eq!(policy.authorize_file(&alias), Err(PolicyError::Symlink));
    }
}
