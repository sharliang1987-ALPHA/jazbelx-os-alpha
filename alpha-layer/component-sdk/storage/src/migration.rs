//! Transactional, resumable schema migrations for ALPHA Native Storage.

use crate::{StorageBackend, StorageError, StorageNamespace, StorageTransaction, MAX_MUTATIONS_PER_TRANSACTION};

pub const SCHEMA_VERSION_KEY: &[u8] = b"__alpha/schema_version";

pub trait MigrationContext {
    fn get(&self, key: &[u8]) -> Result<Option<Vec<u8>>, StorageError>;
    fn put(&mut self, key: Vec<u8>, value: Vec<u8>) -> Result<(), StorageError>;
    fn delete(&mut self, key: Vec<u8>) -> Result<(), StorageError>;
    fn scan(&self, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, Vec<u8>)>, StorageError>;
}

impl<'a, B: StorageBackend> MigrationContext for StorageTransaction<'a, B> {
    fn get(&self, key: &[u8]) -> Result<Option<Vec<u8>>, StorageError> { StorageTransaction::get(self, key) }
    fn put(&mut self, key: Vec<u8>, value: Vec<u8>) -> Result<(), StorageError> { StorageTransaction::put(self, key, value) }
    fn delete(&mut self, key: Vec<u8>) -> Result<(), StorageError> { StorageTransaction::delete(self, key) }
    fn scan(&self, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, Vec<u8>)>, StorageError> { StorageTransaction::scan(self, prefix, limit) }
}

pub trait SchemaMigration {
    fn from_version(&self) -> u32;
    fn to_version(&self) -> u32;
    fn apply(&self, context: &mut dyn MigrationContext) -> Result<(), StorageError>;
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum MigrationError {
    Storage(StorageError),
    InvalidPlan,
    UnsupportedDowngrade { current: u32, target: u32 },
    InvalidSchemaVersion,
}

impl From<StorageError> for MigrationError {
    fn from(value: StorageError) -> Self { Self::Storage(value) }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MigrationReport {
    pub initial_version: u32,
    pub final_version: u32,
    pub applied_steps: u32,
}

pub struct MigrationEngine;

impl MigrationEngine {
    pub fn current_version<B: StorageBackend>(
        backend: &mut B,
        namespace: StorageNamespace,
    ) -> Result<u32, MigrationError> {
        let tx = StorageTransaction::begin(backend, namespace)?;
        read_version(&tx)
    }

    pub fn migrate<B: StorageBackend>(
        backend: &mut B,
        namespace: StorageNamespace,
        target_version: u32,
        migrations: &[&dyn SchemaMigration],
    ) -> Result<MigrationReport, MigrationError> {
        let initial = {
            let tx = StorageTransaction::begin(backend, namespace.clone())?;
            read_version(&tx)?
        };
        if target_version < initial {
            return Err(MigrationError::UnsupportedDowngrade { current: initial, target: target_version });
        }
        if target_version == initial {
            return Ok(MigrationReport { initial_version: initial, final_version: initial, applied_steps: 0 });
        }
        validate_plan(migrations)?;
        let mut version = initial;
        let mut applied = 0u32;
        while version < target_version {
            let migration = migrations.iter().copied()
                .find(|step| step.from_version() == version)
                .ok_or(MigrationError::InvalidPlan)?;
            if migration.to_version() > target_version { return Err(MigrationError::InvalidPlan); }
            let mut tx = StorageTransaction::begin(backend, namespace.clone())?;
            let observed = read_version(&tx)?;
            if observed != version { return Err(MigrationError::InvalidPlan); }
            migration.apply(&mut tx)?;
            tx.put(SCHEMA_VERSION_KEY.to_vec(), migration.to_version().to_le_bytes().to_vec())?;
            tx.commit()?;
            version = migration.to_version();
            applied = applied.checked_add(1).ok_or(MigrationError::InvalidPlan)?;
        }
        Ok(MigrationReport { initial_version: initial, final_version: version, applied_steps: applied })
    }
}

fn read_version<B: StorageBackend>(tx: &StorageTransaction<'_, B>) -> Result<u32, MigrationError> {
    match tx.get(SCHEMA_VERSION_KEY)? {
        None => Ok(0),
        Some(bytes) if bytes.len() == 4 => Ok(u32::from_le_bytes(bytes.try_into().map_err(|_| MigrationError::InvalidSchemaVersion)?)),
        Some(_) => Err(MigrationError::InvalidSchemaVersion),
    }
}

fn validate_plan(migrations: &[&dyn SchemaMigration]) -> Result<(), MigrationError> {
    if migrations.len() > MAX_MUTATIONS_PER_TRANSACTION { return Err(MigrationError::InvalidPlan); }
    for (index, migration) in migrations.iter().enumerate() {
        if migration.to_version() <= migration.from_version() { return Err(MigrationError::InvalidPlan); }
        if migrations.iter().enumerate().any(|(other_index, other)| other_index != index && other.from_version() == migration.from_version()) {
            return Err(MigrationError::InvalidPlan);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{CommitReceipt, Mutation, StoredValue};
    use std::collections::BTreeMap;

    #[derive(Default)]
    struct MemoryBackend {
        generation: u64,
        snapshots: BTreeMap<u64, BTreeMap<Vec<u8>, Vec<u8>>>,
    }

    impl StorageBackend for MemoryBackend {
        fn current_generation(&self, _: &StorageNamespace) -> Result<u64, StorageError> { Ok(self.generation) }
        fn read_at(&self, _: &StorageNamespace, generation: u64, key: &[u8]) -> Result<Option<StoredValue>, StorageError> {
            Ok(self.snapshots.get(&generation).and_then(|rows| rows.get(key)).map(|bytes| StoredValue { bytes: bytes.clone(), generation }))
        }
        fn scan_at(&self, _: &StorageNamespace, generation: u64, prefix: &[u8], limit: usize) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError> {
            Ok(self.snapshots.get(&generation).into_iter().flat_map(|rows| rows.iter())
                .filter(|(key, _)| key.starts_with(prefix)).take(limit)
                .map(|(key, bytes)| (key.clone(), StoredValue { bytes: bytes.clone(), generation })).collect())
        }
        fn commit(&mut self, _: &StorageNamespace, expected: u64, mutations: &[Mutation]) -> Result<CommitReceipt, StorageError> {
            if expected != self.generation {
                return Err(StorageError::Conflict { expected_generation: expected, actual_generation: self.generation });
            }
            let next = self.generation.checked_add(1).ok_or(StorageError::GenerationExhausted)?;
            let mut rows = self.snapshots.get(&self.generation).cloned().unwrap_or_default();
            for mutation in mutations {
                match mutation {
                    Mutation::Put { key, value } => { rows.insert(key.clone(), value.clone()); }
                    Mutation::Delete { key } => { rows.remove(key); }
                }
            }
            let previous = self.generation;
            self.generation = next;
            self.snapshots.insert(next, rows);
            Ok(CommitReceipt { previous_generation: previous, committed_generation: next, mutation_count: mutations.len() })
        }
    }

    struct AddField { from: u32, to: u32 }
    impl SchemaMigration for AddField {
        fn from_version(&self) -> u32 { self.from }
        fn to_version(&self) -> u32 { self.to }
        fn apply(&self, context: &mut dyn MigrationContext) -> Result<(), StorageError> {
            context.put(b"records/new_field".to_vec(), b"default".to_vec())
        }
    }

    fn namespace() -> StorageNamespace { StorageNamespace::new("org.jazbelx.migration-test").unwrap() }

    #[test]
    fn each_migration_and_its_version_commit_atomically() {
        let mut backend = MemoryBackend::default();
        let first = AddField { from: 0, to: 1 };
        let second = AddField { from: 1, to: 2 };
        let report = MigrationEngine::migrate(&mut backend, namespace(), 2, &[&first, &second]).unwrap();
        assert_eq!(report, MigrationReport { initial_version: 0, final_version: 2, applied_steps: 2 });
        assert_eq!(MigrationEngine::current_version(&mut backend, namespace()).unwrap(), 2);
    }

    #[test]
    fn rerunning_migrations_is_idempotent_after_completion() {
        let mut backend = MemoryBackend::default();
        let first = AddField { from: 0, to: 1 };
        MigrationEngine::migrate(&mut backend, namespace(), 1, &[&first]).unwrap();
        let report = MigrationEngine::migrate(&mut backend, namespace(), 1, &[&first]).unwrap();
        assert_eq!(report.applied_steps, 0);
    }

    #[test]
    fn rejects_missing_steps_and_downgrades() {
        let mut backend = MemoryBackend::default();
        assert_eq!(MigrationEngine::migrate(&mut backend, namespace(), 2, &[]).unwrap_err(), MigrationError::InvalidPlan);
        let first = AddField { from: 0, to: 1 };
        MigrationEngine::migrate(&mut backend, namespace(), 1, &[&first]).unwrap();
        assert_eq!(MigrationEngine::migrate(&mut backend, namespace(), 0, &[&first]).unwrap_err(),
            MigrationError::UnsupportedDowngrade { current: 1, target: 0 });
    }

    struct FailingMigration;
    impl SchemaMigration for FailingMigration {
        fn from_version(&self) -> u32 { 0 }
        fn to_version(&self) -> u32 { 1 }
        fn apply(&self, context: &mut dyn MigrationContext) -> Result<(), StorageError> {
            context.put(b"records/partial".to_vec(), b"must-rollback".to_vec())?;
            Err(StorageError::BackendUnavailable)
        }
    }

    #[test]
    fn failed_migration_does_not_advance_version_or_commit_partial_changes() {
        let mut backend = MemoryBackend::default();
        assert!(MigrationEngine::migrate(&mut backend, namespace(), 1, &[&FailingMigration]).is_err());
        assert_eq!(MigrationEngine::current_version(&mut backend, namespace()).unwrap(), 0);
        let tx = StorageTransaction::begin(&mut backend, namespace()).unwrap();
        assert_eq!(tx.get(b"records/partial").unwrap(), None);
    }

    #[test]
    fn malformed_schema_version_fails_closed() {
        let mut backend = MemoryBackend::default();
        let ns = namespace();
        {
            let mut tx = StorageTransaction::begin(&mut backend, ns.clone()).unwrap();
            tx.put(SCHEMA_VERSION_KEY.to_vec(), vec![1, 2]).unwrap();
            tx.commit().unwrap();
        }
        assert_eq!(MigrationEngine::current_version(&mut backend, ns).unwrap_err(), MigrationError::InvalidSchemaVersion);
    }

    #[test]
    fn rejects_duplicate_or_non_monotonic_migration_definitions() {
        let mut backend = MemoryBackend::default();
        let a = AddField { from: 0, to: 1 };
        let b = AddField { from: 0, to: 2 };
        assert_eq!(MigrationEngine::migrate(&mut backend, namespace(), 1, &[&a, &b]).unwrap_err(), MigrationError::InvalidPlan);
        let bad = AddField { from: 2, to: 2 };
        assert_eq!(MigrationEngine::migrate(&mut backend, namespace(), 2, &[&bad]).unwrap_err(), MigrationError::InvalidPlan);
    }
}
