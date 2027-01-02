//! Publisher trust-store contract. Cryptographic verification is deliberately
//! unavailable until a reviewed Ed25519 backend is integrated.
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use serde::{Deserialize, Serialize};
use alpha_native_storage::{StorageBackend, StorageError, StorageNamespace, StorageTransaction, MAX_VALUE_BYTES};

pub const ED25519_PUBLIC_KEY_BYTES: usize = 32;
pub const ED25519_SIGNATURE_BYTES: usize = 64;
const MAX_TRUSTED_KEYS: usize = 4096;
const MAX_CONSUMED_OWNER_NONCES: usize = 100_000;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub enum SignatureAlgorithm { Ed25519 }

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub enum KeyStatus { Active, Revoked }

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct TrustedPublisherKey {
    key_id: String,
    algorithm: SignatureAlgorithm,
    public_key: [u8; ED25519_PUBLIC_KEY_BYTES],
    status: KeyStatus,
}

impl TrustedPublisherKey {
    pub fn key_id(&self) -> &str { &self.key_id }
    pub fn algorithm(&self) -> SignatureAlgorithm { self.algorithm }
    pub fn status(&self) -> KeyStatus { self.status }
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct TrustedKeyStore {
    keys: BTreeMap<String, TrustedPublisherKey>,
    #[serde(default)]
    consumed_owner_nonces: BTreeSet<String>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TrustStoreError {
    InvalidKeyId,
    InvalidPublicKeyLength,
    DuplicateKey,
    KeyCapacityReached,
    NonceCapacityReached,
    UnknownKey,
}

impl fmt::Display for TrustStoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:?}", self) }
}
impl std::error::Error for TrustStoreError {}

impl TrustedKeyStore {
    pub(crate) fn new() -> Self { Self::default() }

    pub(crate) fn register_ed25519(
        &mut self,
        key_id: &str,
        public_key: &[u8],
    ) -> Result<(), TrustStoreError> {
        if !valid_key_id(key_id) { return Err(TrustStoreError::InvalidKeyId); }
        if public_key.len() != ED25519_PUBLIC_KEY_BYTES {
            return Err(TrustStoreError::InvalidPublicKeyLength);
        }
        if self.keys.contains_key(key_id) { return Err(TrustStoreError::DuplicateKey); }
        if self.keys.len() >= MAX_TRUSTED_KEYS { return Err(TrustStoreError::KeyCapacityReached); }
        let mut key = [0u8; ED25519_PUBLIC_KEY_BYTES];
        key.copy_from_slice(public_key);
        self.keys.insert(key_id.to_owned(), TrustedPublisherKey {
            key_id: key_id.to_owned(),
            algorithm: SignatureAlgorithm::Ed25519,
            public_key: key,
            status: KeyStatus::Active,
        });
        Ok(())
    }

    /// Revocation is one-way for a key ID. Rotation requires a new key ID.
    pub(crate) fn revoke(&mut self, key_id: &str) -> Result<(), TrustStoreError> {
        let key = self.keys.get_mut(key_id).ok_or(TrustStoreError::UnknownKey)?;
        key.status = KeyStatus::Revoked;
        Ok(())
    }

    pub fn get(&self, key_id: &str) -> Option<&TrustedPublisherKey> {
        self.keys.get(key_id)
    }

    pub fn len(&self) -> usize { self.keys.len() }
    pub fn is_empty(&self) -> bool { self.keys.is_empty() }

    pub(crate) fn consume_owner_nonce(
        &mut self, owner_key_id: &str, nonce: &[u8; 32],
    ) -> Result<(), TrustStoreError> {
        if !valid_key_id(owner_key_id) { return Err(TrustStoreError::InvalidKeyId); }
        let mut value = String::with_capacity(owner_key_id.len() + 1 + 64);
        value.push_str(owner_key_id);
        value.push(':');
        for byte in nonce { use std::fmt::Write as _; write!(&mut value, "{byte:02x}").expect("String write"); }
        if self.consumed_owner_nonces.contains(&value) { return Err(TrustStoreError::DuplicateKey); }
        if self.consumed_owner_nonces.len() >= MAX_CONSUMED_OWNER_NONCES {
            return Err(TrustStoreError::NonceCapacityReached);
        }
        self.consumed_owner_nonces.insert(value);
        Ok(())
    }

    pub fn is_active(&self, key_id: &str) -> bool {
        self.keys.get(key_id).map_or(false, |key| key.status == KeyStatus::Active)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SignatureVerification {
    key_id: String,
    artifact_sha256: String,
    component_id: String,
    component_version: String,
}

impl SignatureVerification {
    pub fn key_id(&self) -> &str { &self.key_id }
    pub fn artifact_sha256(&self) -> &str { &self.artifact_sha256 }
    pub fn component_id(&self) -> &str { &self.component_id }
    pub fn component_version(&self) -> &str { &self.component_version }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SignatureVerificationError {
    InvalidArtifactDigest,
    InvalidComponentIdentity,
    InvalidComponentVersion,
    InvalidSignatureLength,
    UnknownKey,
    RevokedKey,
    UnsupportedAlgorithm,
    CryptographicBackendUnavailable,
    TrustStateUnavailable,
    InvalidSignature,
}

impl fmt::Display for SignatureVerificationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:?}", self) }
}
impl std::error::Error for SignatureVerificationError {}

/// Verifies a detached Ed25519 signature over a domain-separated canonical message:
/// "ALPHA-COMPONENT-SIGNATURE-V1\0" || digest || "\0" || component_id || "\0" || version.
/// This currently fails closed because no audited Ed25519 implementation is bundled.
pub(crate) fn verify_component_signature(
    store: &TrustedKeyStore,
    key_id: &str,
    artifact_sha256: &str,
    component_id: &str,
    component_version: &str,
    signature: &[u8],
) -> Result<SignatureVerification, SignatureVerificationError> {
    if !valid_sha256(artifact_sha256) {
        return Err(SignatureVerificationError::InvalidArtifactDigest);
    }
    if !valid_component_id(component_id) {
        return Err(SignatureVerificationError::InvalidComponentIdentity);
    }
    if !valid_version(component_version) {
        return Err(SignatureVerificationError::InvalidComponentVersion);
    }
    if signature.len() != ED25519_SIGNATURE_BYTES {
        return Err(SignatureVerificationError::InvalidSignatureLength);
    }
    let key = store.keys.get(key_id).ok_or(SignatureVerificationError::UnknownKey)?;
    if key.status == KeyStatus::Revoked {
        return Err(SignatureVerificationError::RevokedKey);
    }
    match key.algorithm {
        SignatureAlgorithm::Ed25519 => {}
    }
    let _ = (&key.public_key, signature);
    // Do not mint evidence without a real cryptographic verification backend.
    Err(SignatureVerificationError::CryptographicBackendUnavailable)
}

fn valid_key_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 96
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_' || b == b'.')
        && value.as_bytes()[0].is_ascii_lowercase()
}
fn valid_sha256(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}
fn valid_component_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.as_bytes()[0].is_ascii_lowercase()
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}
fn valid_version(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-' || b == b'+')
        && value.as_bytes()[0].is_ascii_alphanumeric()
}

#[cfg(test)]
impl SignatureVerification {
    pub(crate) fn test_only_verified(
        key_id: &str, artifact_sha256: &str, component_id: &str, component_version: &str,
    ) -> Self {
        Self {
            key_id: key_id.to_owned(),
            artifact_sha256: artifact_sha256.to_owned(),
            component_id: component_id.to_owned(),
            component_version: component_version.to_owned(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn registers_exact_ed25519_key_length_and_rejects_duplicates() {
        let mut store = TrustedKeyStore::new();
        assert_eq!(store.register_ed25519("publisher-1", &[7; 31]), Err(TrustStoreError::InvalidPublicKeyLength));
        store.register_ed25519("publisher-1", &[7; 32]).unwrap();
        assert_eq!(store.register_ed25519("publisher-1", &[8; 32]), Err(TrustStoreError::DuplicateKey));
        assert_eq!(store.len(), 1);
    }

    #[test]
    fn revoked_key_cannot_be_used_for_verification() {
        let mut store = TrustedKeyStore::new();
        store.register_ed25519("publisher-1", &[7; 32]).unwrap();
        store.revoke("publisher-1").unwrap();
        let result = verify_component_signature(&store, "publisher-1", &"a".repeat(64),
            "alpha-worker", "1.0.0", &[0; 64]);
        assert_eq!(result, Err(SignatureVerificationError::RevokedKey));
    }

    #[test]
    fn unknown_key_and_malformed_signature_are_rejected() {
        let store = TrustedKeyStore::new();
        assert_eq!(verify_component_signature(&store, "missing", &"a".repeat(64),
            "alpha-worker", "1.0.0", &[0; 64]), Err(SignatureVerificationError::UnknownKey));
        let mut store = TrustedKeyStore::new();
        store.register_ed25519("publisher-1", &[7; 32]).unwrap();
        assert_eq!(verify_component_signature(&store, "publisher-1", &"a".repeat(64),
            "alpha-worker", "1.0.0", &[0; 63]), Err(SignatureVerificationError::InvalidSignatureLength));
    }

    #[test]
    fn active_key_fails_closed_without_crypto_backend() {
        let mut store = TrustedKeyStore::new();
        store.register_ed25519("publisher-1", &[7; 32]).unwrap();
        assert_eq!(verify_component_signature(&store, "publisher-1", &"a".repeat(64),
            "alpha-worker", "1.0.0", &[0; 64]),
            Err(SignatureVerificationError::CryptographicBackendUnavailable));
    }
}


// Durable trust-store state. Persistence protects against accidental loss, not
// malicious rollback or replacement of the storage backend.
// Uses the storage and serde interfaces imported at module scope.

const TRUST_STORE_SCHEMA_VERSION: u16 = 2;
const TRUST_STORE_STORAGE_KEY: &[u8] = b"publisher-trust/state-v1";

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct PersistedTrustStore {
    schema_version: u16,
    anchor_sequence: u64,
    store: TrustedKeyStore,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PersistentTrustStoreError {
    Storage(String),
    CorruptState,
    StateTooLarge,
    AnchorUnavailable,
    AnchorProviderInvalid,
    AnchorMismatch { stored: u64, anchored: u64 },
    AnchorDigestMismatch,
    AnchorSequenceExhausted,
    Trust(TrustStoreError),
}

impl fmt::Display for PersistentTrustStoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for PersistentTrustStoreError {}

/// Failure reported by a platform trust-anchor provider.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TrustAnchorError {
    Unavailable,
    Corrupt,
    HardwareFailure,
}

/// State authenticated by the platform monotonic trust anchor.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TrustAnchorState {
    pub sequence: u64,
    pub state_sha256: String,
}

/// Platform implementation backed by rollback-resistant hardware state.
///
/// # Safety
/// Implementors assert that both sequence and digest are stored/authenticated outside
/// ordinary rollbackable storage, reads are authentic, and compare_and_advance is
/// atomic, durable and strictly monotonic across crashes and power loss. A file,
/// database, or software counter MUST NOT implement this contract.
pub unsafe trait MonotonicTrustAnchor: Send {
    fn provider_id(&self) -> &'static str;
    fn read_state(&mut self) -> Result<TrustAnchorState, TrustAnchorError>;
    fn compare_and_advance(
        &mut self, expected: &TrustAnchorState, next: TrustAnchorState,
    ) -> Result<bool, TrustAnchorError>;
}

/// Runtime-owned trust store. No software fallback exists for the monotonic anchor.
pub struct PersistentTrustedKeyStore<B: StorageBackend, A: MonotonicTrustAnchor> {
    backend: B,
    namespace: StorageNamespace,
    anchor: A,
}

impl<B: StorageBackend, A: MonotonicTrustAnchor> PersistentTrustedKeyStore<B, A> {
    pub(crate) fn open(
        backend: B,
        namespace: StorageNamespace,
        anchor: A,
    ) -> Result<Self, PersistentTrustStoreError> {
        let provider_id = anchor.provider_id();
        if provider_id.is_empty() || provider_id.len() > 64
            || !provider_id.bytes().all(|byte| byte.is_ascii_lowercase()
                || byte.is_ascii_digit() || byte == b'-' || byte == b'_')
        {
            return Err(PersistentTrustStoreError::AnchorProviderInvalid);
        }
        let mut store = Self { backend, namespace, anchor };
        let _ = store.load()?;
        Ok(store)
    }

    pub fn load(&mut self) -> Result<TrustedKeyStore, PersistentTrustStoreError> {
        let generation = self.backend.current_generation(&self.namespace)
            .map_err(persistent_storage_error)?;
        let stored = self.backend.read_at(
            &self.namespace, generation, TRUST_STORE_STORAGE_KEY,
        ).map_err(persistent_storage_error)?;
        let anchored = self.anchor.read_state()
            .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
        let (bytes, sequence) = match stored {
            None => (Vec::new(), 0),
            Some(value) => {
                if value.bytes.len() > MAX_VALUE_BYTES {
                    return Err(PersistentTrustStoreError::StateTooLarge);
                }
                let persisted: PersistedTrustStore = serde_json::from_slice(&value.bytes)
                    .map_err(|_| PersistentTrustStoreError::CorruptState)?;
                if persisted.schema_version != TRUST_STORE_SCHEMA_VERSION {
                    return Err(PersistentTrustStoreError::CorruptState);
                }
                (value.bytes, persisted.anchor_sequence)
            }
        };
        if sequence != anchored.sequence {
            return Err(PersistentTrustStoreError::AnchorMismatch {
                stored: sequence, anchored: anchored.sequence,
            });
        }
        let digest = crate::artifact_verifier::kernel_sha256_bytes(&bytes)
            .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
        if digest != anchored.state_sha256 {
            return Err(PersistentTrustStoreError::AnchorDigestMismatch);
        }
        if bytes.is_empty() { return Ok(TrustedKeyStore::new()); }
        let persisted: PersistedTrustStore = serde_json::from_slice(&bytes)
            .map_err(|_| PersistentTrustStoreError::CorruptState)?;
        validate_trust_store(&persisted.store)?;
        Ok(persisted.store)
    }

    fn update(
        &mut self,
        operation: impl FnOnce(&mut TrustedKeyStore) -> Result<(), TrustStoreError>,
    ) -> Result<(), PersistentTrustStoreError> {
        let mut transaction = StorageTransaction::begin(
            &mut self.backend, self.namespace.clone(),
        ).map_err(persistent_storage_error)?;
        let (mut store, stored_sequence) = match transaction.get(TRUST_STORE_STORAGE_KEY)
            .map_err(persistent_storage_error)? {
            Some(bytes) => {
                if bytes.len() > MAX_VALUE_BYTES {
                    return Err(PersistentTrustStoreError::StateTooLarge);
                }
                let persisted: PersistedTrustStore = serde_json::from_slice(&bytes)
                    .map_err(|_| PersistentTrustStoreError::CorruptState)?;
                if persisted.schema_version != TRUST_STORE_SCHEMA_VERSION {
                    return Err(PersistentTrustStoreError::CorruptState);
                }
                validate_trust_store(&persisted.store)?;
                (persisted.store, persisted.anchor_sequence)
            }
            None => (TrustedKeyStore::new(), 0),
        };
        let anchored = self.anchor.read_state()
            .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
        if stored_sequence != anchored.sequence {
            return Err(PersistentTrustStoreError::AnchorMismatch {
                stored: stored_sequence, anchored: anchored.sequence,
            });
        }
        let stored_digest = match transaction.get(TRUST_STORE_STORAGE_KEY)
            .map_err(persistent_storage_error)? {
            Some(bytes) => crate::artifact_verifier::kernel_sha256_bytes(&bytes)
                .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?,
            None => crate::artifact_verifier::kernel_sha256_bytes(&[])
                .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?,
        };
        if stored_digest != anchored.state_sha256 {
            return Err(PersistentTrustStoreError::AnchorDigestMismatch);
        }
        operation(&mut store).map_err(PersistentTrustStoreError::Trust)?;
        validate_trust_store(&store)?;
        let next_sequence = stored_sequence.checked_add(1)
            .ok_or(PersistentTrustStoreError::AnchorSequenceExhausted)?;
        let bytes = serde_json::to_vec(&PersistedTrustStore {
            schema_version: TRUST_STORE_SCHEMA_VERSION,
            anchor_sequence: next_sequence,
            store,
        }).map_err(|_| PersistentTrustStoreError::CorruptState)?;
        if bytes.len() > MAX_VALUE_BYTES {
            return Err(PersistentTrustStoreError::StateTooLarge);
        }
        let next_digest = crate::artifact_verifier::kernel_sha256_bytes(&bytes)
            .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
        transaction.put(TRUST_STORE_STORAGE_KEY.to_vec(), bytes)
            .map_err(persistent_storage_error)?;
        // Advance the protected counter before ordinary storage. A crash between
        // these steps causes a detectable mismatch (fail-closed), never rollback acceptance.
        let next_anchor = TrustAnchorState {
            sequence: next_sequence,
            state_sha256: next_digest,
        };
        let advanced = self.anchor.compare_and_advance(&anchored, next_anchor)
            .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
        if !advanced {
            let current = self.anchor.read_state()
                .map_err(|_| PersistentTrustStoreError::AnchorUnavailable)?;
            return Err(PersistentTrustStoreError::AnchorMismatch {
                stored: stored_sequence, anchored: current.sequence,
            });
        }
        transaction.commit().map_err(persistent_storage_error)?;
        Ok(())
    }

    pub(crate) fn register_ed25519(
        &mut self, key_id: &str, public_key: &[u8],
    ) -> Result<(), PersistentTrustStoreError> {
        self.update(|store| store.register_ed25519(key_id, public_key))
    }

    pub(crate) fn revoke(&mut self, key_id: &str) -> Result<(), PersistentTrustStoreError> {
        self.update(|store| store.revoke(key_id))
    }

    pub(crate) fn consume_owner_nonce(
        &mut self, owner_key_id: &str, nonce: &[u8; 32],
    ) -> Result<(), PersistentTrustStoreError> {
        self.update(|store| store.consume_owner_nonce(owner_key_id, nonce))
    }

    pub fn is_active(&mut self, key_id: &str) -> Result<bool, PersistentTrustStoreError> {
        Ok(self.load()?.is_active(key_id))
    }

    pub fn len(&mut self) -> Result<usize, PersistentTrustStoreError> {
        Ok(self.load()?.len())
    }

    pub fn is_empty(&mut self) -> Result<bool, PersistentTrustStoreError> {
        Ok(self.load()?.is_empty())
    }
}

fn persistent_storage_error(error: StorageError) -> PersistentTrustStoreError {
    PersistentTrustStoreError::Storage(format!("{error:?}"))
}

fn validate_trust_store(store: &TrustedKeyStore) -> Result<(), PersistentTrustStoreError> {
    if store.keys.len() > MAX_TRUSTED_KEYS
        || store.consumed_owner_nonces.len() > MAX_CONSUMED_OWNER_NONCES {
        return Err(PersistentTrustStoreError::CorruptState);
    }
    for (key_id, key) in &store.keys {
        if !valid_key_id(key_id)
            || key.key_id != *key_id
            || key.algorithm != SignatureAlgorithm::Ed25519
        {
            return Err(PersistentTrustStoreError::CorruptState);
        }
    }
    Ok(())
}


#[cfg(test)]
mod persistent_tests {
    use super::*;
    use alpha_native_storage::{JournalStorageBackend, Mutation, StorageBackend, StorageNamespace};
    use std::fs;
    use std::sync::{Arc, Mutex};

    #[derive(Clone)]
    struct TestAnchor(Arc<Mutex<TrustAnchorState>>);

    impl Default for TestAnchor {
        fn default() -> Self {
            Self(Arc::new(Mutex::new(TrustAnchorState {
                sequence: 0,
                state_sha256: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855".to_owned(),
            })))
        }
    }

    unsafe impl MonotonicTrustAnchor for TestAnchor {
        fn provider_id(&self) -> &'static str { "test-only-memory-anchor" }
        fn read_state(&mut self) -> Result<TrustAnchorState, TrustAnchorError> {
            self.0.lock().map(|value| value.clone()).map_err(|_| TrustAnchorError::HardwareFailure)
        }
        fn compare_and_advance(
            &mut self, expected: &TrustAnchorState, next: TrustAnchorState,
        ) -> Result<bool, TrustAnchorError> {
            let mut value = self.0.lock().map_err(|_| TrustAnchorError::HardwareFailure)?;
            if *value != *expected || next.sequence != expected.sequence.saturating_add(1) {
                return Ok(false);
            }
            *value = next;
            Ok(true)
        }
    }

    fn temp_root(label: &str) -> std::path::PathBuf {
        std::env::temp_dir().join(format!(
            "alpha-trust-store-{}-{}-{}",
            label, std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ))
    }

    #[test]
    fn persistent_trust_store_recovers_keys_and_revocations() {
        let root = temp_root("reopen");
        let namespace = StorageNamespace::new("org.jazbelx.publisher-trust").unwrap();
        let anchor = TestAnchor::default();
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(backend, namespace.clone(), anchor.clone()).unwrap();
            store.register_ed25519("publisher-main", &[0x42; 32]).unwrap();
            assert!(store.is_active("publisher-main").unwrap());
            store.revoke("publisher-main").unwrap();
            assert!(!store.is_active("publisher-main").unwrap());
        }
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(backend, namespace, anchor.clone()).unwrap();
            assert_eq!(store.len().unwrap(), 1);
            assert!(!store.is_active("publisher-main").unwrap());
        }
        let _ = fs::remove_dir_all(root);
    }

    
    #[test]
    fn persistent_trust_store_detects_rollback_against_anchor() {
        let root = temp_root("rollback");
        let namespace = StorageNamespace::new("org.jazbelx.publisher-trust").unwrap();
        let anchor = TestAnchor::default();
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(backend, namespace.clone(), anchor.clone()).unwrap();
            store.register_ed25519("publisher-main", &[0x42; 32]).unwrap();
        }
        // Simulate restoring an older/empty ordinary storage snapshot while the
        // protected monotonic counter remains advanced.
        let rollback_root = temp_root("rollback-empty");
        let backend = JournalStorageBackend::open(&rollback_root).unwrap();
        assert!(matches!(
            PersistentTrustedKeyStore::open(backend, namespace, anchor),
            Err(PersistentTrustStoreError::AnchorMismatch { stored: 0, anchored: 1 })
        ));
        let _ = fs::remove_dir_all(root);
        let _ = fs::remove_dir_all(rollback_root);
    }

    #[test]
    fn persistent_trust_store_detects_same_sequence_state_tampering() {
        let root = temp_root("same-sequence-tamper");
        let namespace = StorageNamespace::new("org.jazbelx.publisher-trust").unwrap();
        let anchor = TestAnchor::default();
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(
                backend, namespace.clone(), anchor.clone(),
            ).unwrap();
            store.register_ed25519("publisher-main", &[0x42; 32]).unwrap();
        }
        {
            let mut backend = JournalStorageBackend::open(&root).unwrap();
            let generation = backend.current_generation(&namespace).unwrap();
            let stored = backend.read_at(&namespace, generation, TRUST_STORE_STORAGE_KEY)
                .unwrap().unwrap();
            let mut persisted: PersistedTrustStore =
                serde_json::from_slice(&stored.bytes).unwrap();
            persisted.store.keys.get_mut("publisher-main").unwrap().public_key[0] ^= 0xff;
            let tampered = serde_json::to_vec(&persisted).unwrap();
            backend.commit(&namespace, generation, &[Mutation::Put {
                key: TRUST_STORE_STORAGE_KEY.to_vec(),
                value: tampered,
            }]).unwrap();
        }
        let backend = JournalStorageBackend::open(&root).unwrap();
        assert!(matches!(
            PersistentTrustedKeyStore::open(backend, namespace, anchor),
            Err(PersistentTrustStoreError::AnchorDigestMismatch)
        ));
        let _ = fs::remove_dir_all(root);
    }


    #[test]
    fn owner_nonce_is_durable_and_replay_is_rejected_after_reopen() {
        let root = temp_root("owner-nonce-replay");
        let namespace = StorageNamespace::new("org.jazbelx.platform-trust").unwrap();
        let anchor = TestAnchor::default();
        let nonce = [0x5au8; 32];
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(
                backend, namespace.clone(), anchor.clone(),
            ).unwrap();
            store.consume_owner_nonce("platform-root-1", &nonce).unwrap();
            assert_eq!(
                store.consume_owner_nonce("platform-root-1", &nonce),
                Err(PersistentTrustStoreError::Trust(TrustStoreError::DuplicateKey)),
            );
        }
        {
            let backend = JournalStorageBackend::open(&root).unwrap();
            let mut store = PersistentTrustedKeyStore::open(
                backend, namespace, anchor,
            ).unwrap();
            assert_eq!(
                store.consume_owner_nonce("platform-root-1", &nonce),
                Err(PersistentTrustStoreError::Trust(TrustStoreError::DuplicateKey)),
            );
        }
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn persistent_trust_store_rejects_unknown_schema() {
        let root = temp_root("schema");
        let namespace = StorageNamespace::new("org.jazbelx.publisher-trust").unwrap();
        let anchor = TestAnchor::default();
        {
            let mut backend = JournalStorageBackend::open(&root).unwrap();
            backend.commit(&namespace, 0, &[Mutation::Put {
                key: TRUST_STORE_STORAGE_KEY.to_vec(),
                value: br#"{"schema_version":77,"store":{"keys":{}}}"#.to_vec(),
            }]).unwrap();
        }
        let backend = JournalStorageBackend::open(&root).unwrap();
        assert!(matches!(
            PersistentTrustedKeyStore::open(backend, namespace, anchor),
            Err(PersistentTrustStoreError::CorruptState)
        ));
        let _ = fs::remove_dir_all(root);
    }
}
