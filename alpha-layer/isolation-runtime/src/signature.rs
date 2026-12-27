//! Publisher trust-store contract. Cryptographic verification is deliberately
//! unavailable until a reviewed Ed25519 backend is integrated.
use std::collections::BTreeMap;
use std::fmt;

pub const ED25519_PUBLIC_KEY_BYTES: usize = 32;
pub const ED25519_SIGNATURE_BYTES: usize = 64;
const MAX_TRUSTED_KEYS: usize = 4096;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SignatureAlgorithm { Ed25519 }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum KeyStatus { Active, Revoked }

#[derive(Clone, Debug, PartialEq, Eq)]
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

#[derive(Clone, Debug, Default)]
pub struct TrustedKeyStore {
    keys: BTreeMap<String, TrustedPublisherKey>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TrustStoreError {
    InvalidKeyId,
    InvalidPublicKeyLength,
    DuplicateKey,
    KeyCapacityReached,
    UnknownKey,
}

impl fmt::Display for TrustStoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:?}", self) }
}
impl std::error::Error for TrustStoreError {}

impl TrustedKeyStore {
    pub fn new() -> Self { Self::default() }

    pub fn register_ed25519(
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
    pub fn revoke(&mut self, key_id: &str) -> Result<(), TrustStoreError> {
        let key = self.keys.get_mut(key_id).ok_or(TrustStoreError::UnknownKey)?;
        key.status = KeyStatus::Revoked;
        Ok(())
    }

    pub fn get(&self, key_id: &str) -> Option<&TrustedPublisherKey> {
        self.keys.get(key_id)
    }

    pub fn len(&self) -> usize { self.keys.len() }
    pub fn is_empty(&self) -> bool { self.keys.is_empty() }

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
    InvalidSignature,
}

impl fmt::Display for SignatureVerificationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:?}", self) }
}
impl std::error::Error for SignatureVerificationError {}

/// Verifies a detached Ed25519 signature over a domain-separated canonical message:
/// "ALPHA-COMPONENT-SIGNATURE-V1\0" || digest || "\0" || component_id || "\0" || version.
/// This currently fails closed because no audited Ed25519 implementation is bundled.
pub fn verify_component_signature(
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
