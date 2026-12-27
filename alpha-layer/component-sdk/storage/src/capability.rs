//! Runtime-enforced, component-scoped storage capabilities.
//!
//! The registry is a trusted Runtime control-plane object. Components must
//! never receive the registry or the underlying storage backend; a trusted
//! host adapter creates a scoped backend for the authenticated component.
use crate::{
    CommitReceipt, Mutation, StorageBackend, StorageError, StorageNamespace, StoredValue,
};
use std::collections::BTreeMap;
use std::sync::{Arc, RwLock};

const RESERVED_SCHEMA_VERSION_KEY: &[u8] = b"__alpha/schema_version";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StorageOperation {
    Read,
    Scan,
    Put,
    Delete,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StorageGrant {
    component_id: String,
    namespace: StorageNamespace,
    read: bool,
    scan: bool,
    put: bool,
    delete: bool,
}

impl StorageGrant {
    pub fn new(
        component_id: impl Into<String>,
        namespace: StorageNamespace,
        read: bool,
        scan: bool,
        put: bool,
        delete: bool,
    ) -> Result<Self, CapabilityError> {
        let component_id = component_id.into();
        let id_bytes = component_id.as_bytes();
        if id_bytes.is_empty()
            || id_bytes.len() > 128
            || !id_bytes[0].is_ascii_lowercase()
            || !(id_bytes[id_bytes.len() - 1].is_ascii_lowercase() || id_bytes[id_bytes.len() - 1].is_ascii_digit())
            || !id_bytes.iter().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'-' || *b == b'.')
            || component_id.contains("..")
            || component_id.split('.').any(|part| part.is_empty() || part.starts_with('-') || part.ends_with('-'))
        {
            return Err(CapabilityError::InvalidComponentId);
        }
        if !(read || scan || put || delete) {
            return Err(CapabilityError::EmptyGrant);
        }
        Ok(Self { component_id, namespace, read, scan, put, delete })
    }

    pub fn component_id(&self) -> &str { &self.component_id }
    pub fn namespace(&self) -> &StorageNamespace { &self.namespace }

    fn allows(&self, operation: StorageOperation) -> bool {
        match operation {
            StorageOperation::Read => self.read,
            StorageOperation::Scan => self.scan,
            StorageOperation::Put => self.put,
            StorageOperation::Delete => self.delete,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum CapabilityError {
    InvalidComponentId,
    EmptyGrant,
    DuplicateGrant,
    UnknownComponent,
    NamespaceMismatch,
    PermissionDenied,
    RegistryUnavailable,
}

#[derive(Clone, Default)]
pub struct StorageGrantRegistry {
    grants: Arc<RwLock<BTreeMap<(String, StorageNamespace), StorageGrant>>>,
}

impl StorageGrantRegistry {
    pub fn new() -> Self { Self::default() }

    /// Registers one exact namespace grant for a component. Re-registration
    /// must be an explicit revoke followed by a new registration.
    pub fn register(&mut self, grant: StorageGrant) -> Result<(), CapabilityError> {
        let key = (grant.component_id.clone(), grant.namespace.clone());
        let mut grants = self.grants.write().map_err(|_| CapabilityError::RegistryUnavailable)?;
        if grants.contains_key(&key) {
            return Err(CapabilityError::DuplicateGrant);
        }
        grants.insert(key, grant);
        Ok(())
    }

    pub fn revoke(&mut self, component_id: &str) -> Result<(), CapabilityError> {
        let mut grants = self.grants.write().map_err(|_| CapabilityError::RegistryUnavailable)?;
        let before = grants.len();
        grants.retain(|(id, _), _| id != component_id);
        if grants.len() == before { Err(CapabilityError::UnknownComponent) } else { Ok(()) }
    }

    /// Creates a backend view bound to the authenticated component and exact
    /// namespace. The caller must obtain component_id from the verified
    /// Runtime identity, never from an untrusted storage request.
    pub fn authorize<'a, B: StorageBackend>(
        &self,
        component_id: &str,
        namespace: &StorageNamespace,
        backend: &'a mut B,
    ) -> Result<AuthorizedStorageBackend<'a, B>, CapabilityError> {
        let grants = self.grants.read().map_err(|_| CapabilityError::RegistryUnavailable)?;
        let grant = grants.get(&(component_id.to_owned(), namespace.clone()))
            .ok_or_else(|| {
                if grants.keys().any(|(id, _)| id == component_id) {
                    CapabilityError::NamespaceMismatch
                } else {
                    CapabilityError::UnknownComponent
                }
            })?
            .clone();
        Ok(AuthorizedStorageBackend { backend, grant })
    }
}

/// A namespace- and operation-scoped view over a trusted backend.
/// It deliberately exposes no filesystem path or backend reference.
pub struct AuthorizedStorageBackend<'a, B: StorageBackend> {
    backend: &'a mut B,
    grant: StorageGrant,
}

impl<B: StorageBackend> AuthorizedStorageBackend<'_, B> {
    pub fn component_id(&self) -> &str { self.grant.component_id() }
    pub fn namespace(&self) -> &StorageNamespace { self.grant.namespace() }

    fn check(&self, operation: StorageOperation) -> Result<(), StorageError> {
        if self.grant.allows(operation) { Ok(()) } else { Err(StorageError::PermissionDenied) }
    }

    fn check_namespace(&self, namespace: &StorageNamespace) -> Result<(), StorageError> {
        if namespace == self.grant.namespace() { Ok(()) } else { Err(StorageError::PermissionDenied) }
    }
}

impl<B: StorageBackend> StorageBackend for AuthorizedStorageBackend<'_, B> {
    fn current_generation(&self, namespace: &StorageNamespace) -> Result<u64, StorageError> {
        self.check_namespace(namespace)?;
        if !(self.grant.read || self.grant.scan || self.grant.put || self.grant.delete) {
            return Err(StorageError::PermissionDenied);
        }
        self.backend.current_generation(namespace)
    }

    fn read_at(
        &self,
        namespace: &StorageNamespace,
        snapshot_generation: u64,
        key: &[u8],
    ) -> Result<Option<StoredValue>, StorageError> {
        self.check_namespace(namespace)?;
        self.check(StorageOperation::Read)?;
        self.backend.read_at(namespace, snapshot_generation, key)
    }

    fn scan_at(
        &self,
        namespace: &StorageNamespace,
        snapshot_generation: u64,
        prefix: &[u8],
        limit: usize,
    ) -> Result<Vec<(Vec<u8>, StoredValue)>, StorageError> {
        self.check_namespace(namespace)?;
        self.check(StorageOperation::Scan)?;
        self.backend.scan_at(namespace, snapshot_generation, prefix, limit)
    }

    fn commit(
        &mut self,
        namespace: &StorageNamespace,
        expected_generation: u64,
        mutations: &[Mutation],
    ) -> Result<CommitReceipt, StorageError> {
        self.check_namespace(namespace)?;
        for mutation in mutations {
            match mutation {
                Mutation::Put { key, .. } => {
                    self.check(StorageOperation::Put)?;
                    if key.as_slice() == RESERVED_SCHEMA_VERSION_KEY { return Err(StorageError::PermissionDenied); }
                }
                Mutation::Delete { key } => {
                    self.check(StorageOperation::Delete)?;
                    if key.as_slice() == RESERVED_SCHEMA_VERSION_KEY { return Err(StorageError::PermissionDenied); }
                }
            }
        }
        self.backend.commit(namespace, expected_generation, mutations)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;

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
            Ok(self.rows.get(&(ns.as_str().to_owned(), key.to_vec())).map(|bytes| StoredValue {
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
            if expected != self.generation {
                return Err(StorageError::Conflict { expected_generation: expected, actual_generation: self.generation });
            }
            let next = self.generation.checked_add(1).ok_or(StorageError::GenerationExhausted)?;
            for mutation in mutations {
                match mutation {
                    Mutation::Put { key, value } => { self.rows.insert((ns.as_str().to_owned(), key.clone()), value.clone()); }
                    Mutation::Delete { key } => { self.rows.remove(&(ns.as_str().to_owned(), key.clone())); }
                }
            }
            let previous = self.generation;
            self.generation = next;
            Ok(CommitReceipt { previous_generation: previous, committed_generation: next, mutation_count: mutations.len() })
        }
    }

    fn ns(value: &str) -> StorageNamespace { StorageNamespace::new(value).unwrap() }
    fn grant(read: bool, scan: bool, put: bool, delete: bool) -> StorageGrant {
        StorageGrant::new("alpha-notes", ns("org.alpha.notes"), read, scan, put, delete).unwrap()
    }

    #[test]
    fn rejects_invalid_or_empty_grants() {
        assert_eq!(StorageGrant::new("../escape", ns("org.alpha.notes"), true, false, false, false), Err(CapabilityError::InvalidComponentId));
        assert_eq!(StorageGrant::new("alpha-notes", ns("org.alpha.notes"), false, false, false, false), Err(CapabilityError::EmptyGrant));
    }

    #[test]
    fn component_ids_support_reverse_domain_notation_and_multiple_namespaces() {
        let mut registry = StorageGrantRegistry::new();
        let first = StorageGrant::new("org.jazbelx.project-manager", ns("org.jazbelx.project-manager"), true, true, true, true).unwrap();
        let second = StorageGrant::new("org.jazbelx.project-manager", ns("org.jazbelx.project-manager.cache"), true, true, true, false).unwrap();
        registry.register(first).unwrap();
        registry.register(second).unwrap();
        let mut backend = MemoryBackend::default();
        assert!(registry.authorize("org.jazbelx.project-manager", &ns("org.jazbelx.project-manager.cache"), &mut backend).is_ok());
        registry.revoke("org.jazbelx.project-manager").unwrap();
        assert!(matches!(registry.authorize("org.jazbelx.project-manager", &ns("org.jazbelx.project-manager"), &mut backend), Err(CapabilityError::UnknownComponent)));
    }

    #[test]
    fn rejects_unknown_component_and_wrong_namespace() {
        let registry = StorageGrantRegistry::new();
        let mut backend = MemoryBackend::default();
        assert!(matches!(registry.authorize("unknown", &ns("org.alpha.notes"), &mut backend), Err(CapabilityError::UnknownComponent)));
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, false, false, false)).unwrap();
        assert!(matches!(registry.authorize("alpha-notes", &ns("org.alpha.other"), &mut backend), Err(CapabilityError::NamespaceMismatch)));
    }

    #[test]
    fn read_only_grant_cannot_write_or_delete() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, true, false, false)).unwrap();
        let mut backend = MemoryBackend::default();
        let mut scoped = registry.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend).unwrap();
        assert_eq!(scoped.commit(&ns("org.alpha.notes"), 0, &[Mutation::Put { key: b"k".to_vec(), value: b"v".to_vec() }]), Err(StorageError::PermissionDenied));
        assert_eq!(scoped.commit(&ns("org.alpha.notes"), 0, &[Mutation::Delete { key: b"k".to_vec() }]), Err(StorageError::PermissionDenied));
    }

    #[test]
    fn write_only_grant_cannot_read() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(false, false, true, false)).unwrap();
        let mut backend = MemoryBackend::default();
        let scoped = registry.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend).unwrap();
        assert_eq!(scoped.read_at(&ns("org.alpha.notes"), 0, b"k"), Err(StorageError::PermissionDenied));
    }

    #[test]
    fn grant_allows_only_its_namespace_and_declared_operations() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, true, true, false)).unwrap();
        let mut backend = MemoryBackend::default();
        let mut scoped = registry.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend).unwrap();
        assert!(scoped.commit(&ns("org.alpha.notes"), 0, &[Mutation::Put { key: b"k".to_vec(), value: b"v".to_vec() }]).is_ok());
        assert_eq!(scoped.commit(&ns("org.alpha.notes"), 1, &[Mutation::Delete { key: b"k".to_vec() }]), Err(StorageError::PermissionDenied));
        assert_eq!(scoped.read_at(&ns("org.alpha.other"), 1, b"k"), Err(StorageError::PermissionDenied));
    }

    #[test]
    fn component_cannot_modify_reserved_schema_version() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, true, true, true)).unwrap();
        let mut backend = MemoryBackend::default();
        let mut scoped = registry.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend).unwrap();
        assert_eq!(
            scoped.commit(&ns("org.alpha.notes"), 0, &[Mutation::Put {
                key: RESERVED_SCHEMA_VERSION_KEY.to_vec(), value: b"99".to_vec()
            }]),
            Err(StorageError::PermissionDenied)
        );
        assert_eq!(backend.generation, 0);
    }

    #[test]
    fn revocation_is_shared_with_cloned_runtime_registry_handles() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, true, true, true)).unwrap();
        let runtime_handle = registry.clone();
        registry.revoke("alpha-notes").unwrap();
        let mut backend = MemoryBackend::default();
        assert!(matches!(
            runtime_handle.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend),
            Err(CapabilityError::UnknownComponent)
        ));
    }

    #[test]
    fn revoke_prevents_new_capability_issuance() {
        let mut registry = StorageGrantRegistry::new();
        registry.register(grant(true, false, false, false)).unwrap();
        registry.revoke("alpha-notes").unwrap();
        let mut backend = MemoryBackend::default();
        assert!(matches!(registry.authorize("alpha-notes", &ns("org.alpha.notes"), &mut backend), Err(CapabilityError::UnknownComponent)));
    }
}
