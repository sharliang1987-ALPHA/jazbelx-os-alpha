//! ALPHA Native Storage Contract v0.1.
//!
//! This crate defines the trusted-host storage contract and a transaction
//! coordinator. It deliberately contains no filesystem or database driver.
//! A Runtime-owned backend must enforce the granted namespace, provide a
//! consistent snapshot, atomically compare the generation and commit every
//! mutation, and return only after durable persistence.
//!
//! Components must request storage through the ALPHA host ABI. This API is
//! for trusted Runtime adapters; it is not itself a sandbox or permission grant.

use std::collections::BTreeMap;

pub mod capability;
pub mod host_api;
pub mod ipc;
#[cfg(target_os = "linux")]
pub mod unix;
#[cfg(target_os = "linux")]
pub use unix::{PeerCredentials, UnixIpcError, UnixStorageIpcServer};
pub use ipc::{IpcFrame, IpcProtocolError, StorageIpcBroker, StorageIpcSession, IPC_HEADER_BYTES, IPC_MAGIC, IPC_MAX_PAYLOAD_BYTES, IPC_PROTOCOL_VERSION, IPC_REQUEST_KIND, IPC_RESPONSE_KIND};
pub use host_api::{HostLifecycleError, StorageHost, STORAGE_OPCODE_DELETE, STORAGE_OPCODE_PUT, STORAGE_OPCODE_READ, STORAGE_OPCODE_SCAN};
pub use capability::{AuthorizedStorageBackend, CapabilityError, StorageGrant, StorageGrantRegistry, StorageOperation};
pub mod journal;
pub use journal::JournalStorageBackend;
pub mod migration;
pub use migration::{MigrationContext, MigrationEngine, MigrationError, MigrationReport, SchemaMigration};

pub const STORAGE_CONTRACT_VERSION: u16 = 1;
pub const MAX_NAMESPACE_BYTES: usize = 128;
pub const MAX_KEY_BYTES: usize = 1024;
pub const MAX_VALUE_BYTES: usize = 1024 * 1024;
pub const MAX_MUTATIONS_PER_TRANSACTION: usize = 4096;
pub const MAX_SCAN_ROWS: usize = 10_000;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum StorageError {
    InvalidNamespace,
    InvalidKey,
    ValueTooLarge,
    TransactionTooLarge,
    NotFound,
    Conflict { expected_generation: u64, actual_generation: u64 },
    GenerationExhausted,
    BackendUnavailable,
    CorruptData,
    PermissionDenied,
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct StorageNamespace(String);

impl StorageNamespace {
    pub fn new(value: impl Into<String>) -> Result<Self, StorageError> {
        let value = value.into();
        if value.is_empty()
            || value.len() > MAX_NAMESPACE_BYTES
            || !value.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
            || value.starts_with('.')
        {
            return Err(StorageError::InvalidNamespace);
        }
        Ok(Self(value))
    }

    pub fn as_str(&self) -> &str { &self.0 }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoredValue {
    pub bytes: Vec<u8>,
    pub generation: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Mutation {
    Put { key: Vec<u8>, value: Vec<u8> },
    Delete { key: Vec<u8> },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommitReceipt {
    pub previous_generation: u64,
    pub committed_generation: u64,
    pub mutation_count: usize,
}

/// Implemented only by a trusted ALPHA Runtime storage adapter.
///
/// Contract requirements:
/// - read_at/scan_at must return data from exactly the requested snapshot.
/// - commit must compare generation and apply all mutations atomically.
/// - commit must durably flush before returning success.
/// - recovery and journal validation must complete before the backend is ready.
/// - namespace authorization must be checked on every operation.
pub trait StorageBackend {
    fn current_generation(&self, namespace: &StorageNamespace) -> Result<u64, StorageError>;

    fn read_at(
        &self,
        namespace: &StorageNamespace,
        snapshot_generation: u64,
        key: &[u8],
    ) -> Result<Option<StoredValue>, StorageError>;

    fn scan_at(
        &self,
        namespace: &StorageNamespace,
        snapshot_generation: u64,
        prefix: &[u8],
        limit: usize,
    ) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError>;

    fn commit(
        &mut self,
        namespace: &StorageNamespace,
        expected_generation: u64,
        mutations: &[Mutation],
    ) -> Result<CommitReceipt, StorageError>;
}

/// A transaction is isolated to one namespace and one backend snapshot.
/// Dropping it without commit is a rollback; no mutation reaches the backend.
pub struct StorageTransaction<'a, B: StorageBackend> {
    backend: &'a mut B,
    namespace: StorageNamespace,
    base_generation: u64,
    writes: BTreeMap<Vec<u8>, Option<Vec<u8>>>,
    finished: bool,
}

impl<'a, B: StorageBackend> StorageTransaction<'a, B> {
    pub fn begin(
        backend: &'a mut B,
        namespace: StorageNamespace,
    ) -> Result<Self, StorageError> {
        let base_generation = backend.current_generation(&namespace)?;
        Ok(Self {
            backend,
            namespace,
            base_generation,
            writes: BTreeMap::new(),
            finished: false,
        })
    }

    pub fn base_generation(&self) -> u64 { self.base_generation }

    pub fn get(&self, key: &[u8]) -> Result<Option<Vec<u8>>, StorageError> {
        validate_key(key)?;
        if let Some(value) = self.writes.get(key) {
            return Ok(value.clone());
        }
        Ok(self.backend
            .read_at(&self.namespace, self.base_generation, key)?
            .map(|stored| stored.bytes))
    }

    pub fn put(&mut self, key: Vec<u8>, value: Vec<u8>) -> Result<(), StorageError> {
        self.ensure_open()?;
        validate_key(&key)?;
        if value.len() > MAX_VALUE_BYTES { return Err(StorageError::ValueTooLarge); }
        self.reserve_mutation(&key)?;
        self.writes.insert(key, Some(value));
        Ok(())
    }

    pub fn delete(&mut self, key: Vec<u8>) -> Result<(), StorageError> {
        self.ensure_open()?;
        validate_key(&key)?;
        self.reserve_mutation(&key)?;
        self.writes.insert(key, None);
        Ok(())
    }

    pub fn scan(&self, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, Vec<u8>)>, StorageError> {
        if limit == 0 || limit > MAX_SCAN_ROWS { return Err(StorageError::TransactionTooLarge); }
        let base = self.backend.scan_at(&self.namespace, self.base_generation, prefix, limit)?;
        let mut merged: BTreeMap<Vec<u8>, Vec<u8>> = base
            .into_iter()
            .map(|(key, value)| (key, value.bytes))
            .collect();
        for (key, value) in &self.writes {
            if key.starts_with(prefix) {
                match value {
                    Some(bytes) => { merged.insert(key.clone(), bytes.clone()); }
                    None => { merged.remove(key); }
                }
            }
        }
        Ok(merged.into_iter().take(limit).collect())
    }

    pub fn commit(mut self) -> Result<CommitReceipt, StorageError> {
        self.ensure_open()?;
        if self.writes.is_empty() { return Err(StorageError::TransactionTooLarge); }
        let mutations: Vec<Mutation> = self.writes
            .iter()
            .map(|(key, value)| match value {
                Some(bytes) => Mutation::Put { key: key.clone(), value: bytes.clone() },
                None => Mutation::Delete { key: key.clone() },
            })
            .collect();
        let receipt = self.backend.commit(&self.namespace, self.base_generation, &mutations)?;
        if receipt.previous_generation != self.base_generation
            || receipt.committed_generation <= receipt.previous_generation
            || receipt.mutation_count != mutations.len()
        {
            return Err(StorageError::CorruptData);
        }
        self.finished = true;
        Ok(receipt)
    }

    fn ensure_open(&self) -> Result<(), StorageError> {
        if self.finished { Err(StorageError::BackendUnavailable) } else { Ok(()) }
    }

    fn reserve_mutation(&self, key: &[u8]) -> Result<(), StorageError> {
        if !self.writes.contains_key(key) && self.writes.len() >= MAX_MUTATIONS_PER_TRANSACTION {
            return Err(StorageError::TransactionTooLarge);
        }
        Ok(())
    }
}

fn validate_key(key: &[u8]) -> Result<(), StorageError> {
    if key.is_empty() || key.len() > MAX_KEY_BYTES || key.contains(&0) {
        return Err(StorageError::InvalidKey);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Default)]
    struct MemoryBackend {
        generation: u64,
        rows: BTreeMap<(String, Vec<u8>), Vec<u8>>,
    }

    impl StorageBackend for MemoryBackend {
        fn current_generation(&self, _: &StorageNamespace) -> Result<u64, StorageError> {
            Ok(self.generation)
        }
        fn read_at(&self, ns: &StorageNamespace, _: u64, key: &[u8]) -> Result<Option<StoredValue>, StorageError> {
            Ok(self.rows.get(&(ns.0.clone(), key.to_vec())).map(|bytes| StoredValue {
                bytes: bytes.clone(), generation: self.generation
            }))
        }
        fn scan_at(&self, ns: &StorageNamespace, _: u64, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError> {
            Ok(self.rows.iter().filter_map(|((name, key), value)| {
                (name == ns.as_str() && key.starts_with(prefix)).then(|| (
                    key.clone(), StoredValue { bytes: value.clone(), generation: self.generation }
                ))
            }).take(limit).collect())
        }
        fn commit(&mut self, ns: &StorageNamespace, expected: u64, mutations: &[Mutation]) -> Result<CommitReceipt, StorageError> {
            if self.generation != expected {
                return Err(StorageError::Conflict { expected_generation: expected, actual_generation: self.generation });
            }
            let next = self.generation.checked_add(1).ok_or(StorageError::GenerationExhausted)?;
            for mutation in mutations {
                match mutation {
                    Mutation::Put { key, value } => { self.rows.insert((ns.0.clone(), key.clone()), value.clone()); }
                    Mutation::Delete { key } => { self.rows.remove(&(ns.0.clone(), key.clone())); }
                }
            }
            let previous = self.generation;
            self.generation = next;
            Ok(CommitReceipt { previous_generation: previous, committed_generation: next, mutation_count: mutations.len() })
        }
    }

    fn ns() -> StorageNamespace { StorageNamespace::new("org.jazbelx.project-manager").unwrap() }

    #[test]
    fn validates_namespace() {
        assert!(StorageNamespace::new("valid.namespace-1").is_ok());
        assert_eq!(StorageNamespace::new("../escape"), Err(StorageError::InvalidNamespace));
    }

    #[test]
    fn rejects_empty_or_oversized_keys() {
        assert_eq!(validate_key(&[]), Err(StorageError::InvalidKey));
        assert_eq!(validate_key(&vec![1; MAX_KEY_BYTES + 1]), Err(StorageError::InvalidKey));
    }

    #[test]
    fn commits_and_reads_value() {
        let mut backend = MemoryBackend::default();
        let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        tx.put(b"project/1".to_vec(), b"record".to_vec()).unwrap();
        let receipt = tx.commit().unwrap();
        assert_eq!(receipt.committed_generation, 1);
        let tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        assert_eq!(tx.get(b"project/1").unwrap(), Some(b"record".to_vec()));
    }

    #[test]
    fn drop_rolls_back_uncommitted_changes() {
        let mut backend = MemoryBackend::default();
        {
            let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
            tx.put(b"k".to_vec(), b"v".to_vec()).unwrap();
        }
        assert_eq!(backend.generation, 0);
        assert!(backend.rows.is_empty());
    }

    #[test]
    fn rejects_generation_conflict_at_backend_boundary() {
        let mut backend = MemoryBackend::default();
        let ns = ns();
        let base = backend.current_generation(&ns).unwrap();
        backend.generation = 1;
        let error = backend.commit(&ns, base, &[Mutation::Put { key: b"k".to_vec(), value: b"v".to_vec() }]).unwrap_err();
        assert_eq!(error, StorageError::Conflict { expected_generation: 0, actual_generation: 1 });
    }

    #[test]
    fn transaction_reads_its_own_writes() {
        let mut backend = MemoryBackend::default();
        let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        tx.put(b"k".to_vec(), b"v".to_vec()).unwrap();
        assert_eq!(tx.get(b"k").unwrap(), Some(b"v".to_vec()));
    }

    #[test]
    fn delete_hides_key_inside_transaction() {
        let mut backend = MemoryBackend::default();
        {
            let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
            tx.put(b"k".to_vec(), b"v".to_vec()).unwrap();
            tx.commit().unwrap();
        }
        let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        tx.delete(b"k".to_vec()).unwrap();
        assert_eq!(tx.get(b"k").unwrap(), None);
    }

    #[test]
    fn rejects_oversized_values() {
        let mut backend = MemoryBackend::default();
        let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        assert_eq!(tx.put(b"k".to_vec(), vec![0; MAX_VALUE_BYTES + 1]), Err(StorageError::ValueTooLarge));
    }

    #[test]
    fn scan_merges_pending_mutations() {
        let mut backend = MemoryBackend::default();
        let mut tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        tx.put(b"project/1".to_vec(), b"one".to_vec()).unwrap();
        tx.put(b"project/2".to_vec(), b"two".to_vec()).unwrap();
        let rows = tx.scan(b"project/", 10).unwrap();
        assert_eq!(rows.len(), 2);
    }

    #[test]
    fn rejects_empty_commit() {
        let mut backend = MemoryBackend::default();
        let tx = StorageTransaction::begin(&mut backend, ns()).unwrap();
        assert_eq!(tx.commit(), Err(StorageError::TransactionTooLarge));
    }
}
