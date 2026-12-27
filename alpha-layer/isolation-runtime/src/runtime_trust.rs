//! Runtime-only facade for publisher trust administration.
//!
//! Component-facing APIs must never expose this type or its mutation methods.
//! Platform trust-anchor provisioning and operator authorization remain outside
//! this crate until a concrete hardware provider is integrated.

use alpha_native_storage::{StorageBackend, StorageNamespace};

use crate::signature::{
    verify_component_signature, MonotonicTrustAnchor, PersistentTrustStoreError,
    PersistentTrustedKeyStore, SignatureVerification, SignatureVerificationError,
};

pub(crate) struct RuntimeTrustAuthority<B: StorageBackend, A: MonotonicTrustAnchor> {
    store: PersistentTrustedKeyStore<B, A>,
}

impl<B: StorageBackend, A: MonotonicTrustAnchor> RuntimeTrustAuthority<B, A> {
    pub(crate) fn open(
        backend: B,
        namespace: StorageNamespace,
        anchor: A,
    ) -> Result<Self, PersistentTrustStoreError> {
        Ok(Self {
            store: PersistentTrustedKeyStore::open(backend, namespace, anchor)?,
        })
    }

    /// Provisioning must be called only after an authenticated platform-owner action.
    pub(crate) fn provision_publisher(
        &mut self,
        key_id: &str,
        public_key: &[u8],
    ) -> Result<(), PersistentTrustStoreError> {
        self.store.register_ed25519(key_id, public_key)
    }

    /// Revocation is permanent for this key ID; rotation requires a new key ID.
    pub(crate) fn revoke_publisher(
        &mut self,
        key_id: &str,
    ) -> Result<(), PersistentTrustStoreError> {
        self.store.revoke(key_id)
    }

    pub(crate) fn verify_component(
        &mut self,
        key_id: &str,
        artifact_sha256: &str,
        component_id: &str,
        component_version: &str,
        signature: &[u8],
    ) -> Result<SignatureVerification, SignatureVerificationError> {
        let keys = self.store.load().map_err(|_| {
            SignatureVerificationError::CryptographicBackendUnavailable
        })?;
        verify_component_signature(
            &keys,
            key_id,
            artifact_sha256,
            component_id,
            component_version,
            signature,
        )
    }
}
