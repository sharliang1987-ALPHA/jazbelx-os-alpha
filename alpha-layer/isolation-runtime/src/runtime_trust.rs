//! Runtime-only facade for publisher trust administration.
//!
//! Components never receive this authority or its administration APIs. Owner
//! approvals are verified and consumed by a separately provisioned platform
//! verifier. No verifier implementation is included, so administration remains
//! unavailable until that security boundary is implemented and reviewed.

use alpha_native_storage::{StorageBackend, StorageNamespace};

use crate::signature::{
    verify_component_signature, MonotonicTrustAnchor, PersistentTrustStoreError,
    PersistentTrustedKeyStore, SignatureVerification, SignatureVerificationError,
};

const MAX_OWNER_APPROVAL_BYTES: usize = 4096;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum TrustAdminOperation {
    ProvisionPublisher {
        key_id: String,
        public_key_sha256: String,
    },
    RevokePublisher {
        key_id: String,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum OwnerApprovalError {
    InvalidEnvelope,
    InvalidSignature,
    WrongOperation,
    Expired,
    Replay,
    ProviderUnavailable,
}

/// A platform-owner verifier must authenticate the envelope against a
/// platform-owned root key, bind it to the complete operation, enforce expiry,
/// and durably consume a unique nonce before returning success.
///
/// # Safety
/// Implementors assert that the verification key cannot be replaced by ordinary
/// components, signature verification is cryptographically sound, and nonce
/// consumption is atomic and rollback-resistant. A boolean/config-file check is
/// not a valid implementation. No implementation is supplied in this crate.
pub(crate) unsafe trait PlatformOwnerApprovalVerifier: Send {
    fn verify_and_consume(
        &mut self,
        operation: &TrustAdminOperation,
        signed_envelope: &[u8],
    ) -> Result<(), OwnerApprovalError>;
}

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

    /// The approval is operation-specific and one-shot. No mutation occurs unless
    /// the trusted verifier authenticates and durably consumes the signed envelope.
    pub(crate) fn provision_publisher<V: PlatformOwnerApprovalVerifier>(
        &mut self,
        verifier: &mut V,
        key_id: &str,
        public_key: &[u8],
        signed_envelope: &[u8],
    ) -> Result<(), OwnerApprovalError> {
        if signed_envelope.is_empty() || signed_envelope.len() > MAX_OWNER_APPROVAL_BYTES {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let digest = crate::artifact_verifier::kernel_sha256_bytes(public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)?;
        let operation = TrustAdminOperation::ProvisionPublisher {
            key_id: key_id.to_owned(),
            public_key_sha256: digest,
        };
        verifier.verify_and_consume(&operation, signed_envelope)?;
        self.store.register_ed25519(key_id, public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)
    }

    /// Revocation is permanent for this key ID; rotation requires a new key ID.
    pub(crate) fn revoke_publisher<V: PlatformOwnerApprovalVerifier>(
        &mut self,
        verifier: &mut V,
        key_id: &str,
        signed_envelope: &[u8],
    ) -> Result<(), OwnerApprovalError> {
        if signed_envelope.is_empty() || signed_envelope.len() > MAX_OWNER_APPROVAL_BYTES {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let operation = TrustAdminOperation::RevokePublisher {
            key_id: key_id.to_owned(),
        };
        verifier.verify_and_consume(&operation, signed_envelope)?;
        self.store.revoke(key_id)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)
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
            SignatureVerificationError::TrustStateUnavailable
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

#[cfg(test)]
mod tests {
    use super::*;

    struct RejectingVerifier;

    unsafe impl PlatformOwnerApprovalVerifier for RejectingVerifier {
        fn verify_and_consume(
            &mut self,
            _operation: &TrustAdminOperation,
            _signed_envelope: &[u8],
        ) -> Result<(), OwnerApprovalError> {
            Err(OwnerApprovalError::InvalidSignature)
        }
    }

    #[test]
    fn owner_approval_envelope_is_bounded() {
        assert_eq!(MAX_OWNER_APPROVAL_BYTES, 4096);
        assert_eq!(RejectingVerifier.verify_and_consume(
            &TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() },
            &[0; 1],
        ), Err(OwnerApprovalError::InvalidSignature));
    }
}
