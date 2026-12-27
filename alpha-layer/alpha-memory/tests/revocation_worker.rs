use alpha_memory_policy::{safe_index::SafeIndexer, store::MemoryStore};
use std::fs;
use std::path::PathBuf;
use std::sync::{Arc, Barrier};
use std::thread;

fn temp_dir() -> PathBuf {
    let path =
        std::env::temp_dir().join(format!("alpha-memory-worker-revoke-{}", std::process::id()));
    let _ = fs::remove_dir_all(&path);
    fs::create_dir_all(&path).unwrap();
    path
}

#[test]
fn revocation_cancels_a_detached_worker_before_scan() {
    let root = temp_dir();
    fs::write(root.join("main.rs"), "fn main() {}").unwrap();

    let mut store = MemoryStore::in_memory().unwrap();
    store
        .create_project_for_principal("p1", "Project", "owner1", "now")
        .unwrap();
    store.grant_root("p1", "root1", &root, "now").unwrap();

    let indexer = SafeIndexer::default();
    let (policy, cancelled) = indexer.prepare_store_scan(&store).unwrap();
    let gate = Arc::new(Barrier::new(2));
    let worker_gate = Arc::clone(&gate);
    let worker_cancelled = Arc::clone(&cancelled);

    let worker = thread::spawn(move || {
        worker_gate.wait();
        SafeIndexer::default()
            .scan(&policy, worker_cancelled)
            .unwrap()
    });

    // The worker owns only the detached policy and cancellation signal.
    // Revocation must reach it without sharing the SQLite connection.
    assert!(store.revoke_root("root1", "revoked").unwrap());
    gate.wait();

    let report = worker.join().unwrap();
    assert!(report.cancelled);
    assert!(report.files_accepted.is_empty());

    fs::remove_dir_all(root).unwrap();
}
