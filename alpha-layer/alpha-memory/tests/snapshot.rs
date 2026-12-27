use alpha_memory_policy::{ConsentPolicy, PolicyError};
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

struct TempDir(PathBuf);

impl TempDir {
    fn new() -> Self {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let path =
            std::env::temp_dir().join(format!("alpha-memory-snapshot-{}-{id}", std::process::id()));
        fs::create_dir_all(&path).unwrap();
        Self(path)
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn snapshot_bytes_and_metadata_describe_the_same_file() {
    let temp = TempDir::new();
    let file = temp.0.join("module.rs");
    let source = b"pub fn alpha_memory() -> bool { true }";
    fs::write(&file, source).unwrap();

    let mut policy = ConsentPolicy::new();
    policy.grant_root(&temp.0).unwrap();

    let snapshot = policy.read_authorized_file_snapshot(&file).unwrap();
    assert_eq!(snapshot.bytes, source);
    assert_eq!(snapshot.size_bytes, source.len() as u64);
    assert_eq!(snapshot.canonical_path, fs::canonicalize(&file).unwrap());
    assert!(snapshot.modified_unix_seconds.is_some());
}

#[test]
fn snapshot_rejects_secret_markers_before_returning_bytes() {
    let temp = TempDir::new();
    let file = temp.0.join("config.rs");
    fs::write(&file, b"const TOKEN: &str = \"access_token=private\";").unwrap();

    let mut policy = ConsentPolicy::new();
    policy.grant_root(&temp.0).unwrap();

    assert_eq!(
        policy.read_authorized_file_snapshot(&file).unwrap_err(),
        PolicyError::SensitiveContent
    );
}

#[test]
fn snapshot_enforces_the_configured_read_limit() {
    let temp = TempDir::new();
    let file = temp.0.join("large.rs");
    fs::write(&file, b"123456789").unwrap();

    let mut policy = ConsentPolicy::new().with_max_file_bytes(4);
    policy.grant_root(&temp.0).unwrap();

    assert!(matches!(
        policy.read_authorized_file_snapshot(&file),
        Err(PolicyError::FileTooLarge {
            actual: 9,
            limit: 4
        })
    ));
}
