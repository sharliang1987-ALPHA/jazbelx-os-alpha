//! Production Ed25519 provider, compiled only for explicitly provisioned builds.
//!
//! The installation public key is a raw 32-byte file supplied by the offline
//! release process. It is intentionally absent from the source repository.
use ed25519_dalek::{Signature, VerifyingKey};

use super::{
    InstallationManifestVerifier, OwnerApprovalError, OwnerApprovalSignatureVerifier,
    PlatformOwnerRootKey,
};

const INSTALLATION_ROOT_PUBLIC_KEY: &[u8; 32] =
    include_bytes!("../../config/owner-root/installation-root.pub");

/// Uses the installation root embedded in the platform image for ALPHAROT
/// manifests, and the authenticated PlatformOwnerRootKey for owner approvals.
pub(crate) struct EmbeddedInstallationRootVerifier;

fn verify_ed25519(
    public_key: &[u8; 32],
    message: &[u8],
    signature: &[u8; 64],
) -> Result<(), OwnerApprovalError> {
    let key = VerifyingKey::from_bytes(public_key)
        .map_err(|_| OwnerApprovalError::InvalidSignature)?;
    let signature = Signature::from_bytes(signature);
    key.verify_strict(message, &signature)
        .map_err(|_| OwnerApprovalError::InvalidSignature)
}

// SAFETY: this provider uses only the compile-time installation key above.
// It never resolves the installation authority from manifest or runtime input.
unsafe impl InstallationManifestVerifier for EmbeddedInstallationRootVerifier {
    fn verify_installation_signature(
        &mut self,
        domain_separated_message: &[u8],
        signature: &[u8; 64],
    ) -> Result<(), OwnerApprovalError> {
        verify_ed25519(INSTALLATION_ROOT_PUBLIC_KEY, domain_separated_message, signature)
    }
}

// SAFETY: the verifier uses the exact key carried by PlatformOwnerRootKey,
// which can only be constructed by the authenticated platform bootstrap path.
unsafe impl OwnerApprovalSignatureVerifier for EmbeddedInstallationRootVerifier {
    fn verify(
        &mut self,
        pinned_root: &PlatformOwnerRootKey,
        message: &[u8],
        signature: &[u8; 64],
    ) -> Result<(), OwnerApprovalError> {
        verify_ed25519(pinned_root.public_key(), message, signature)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn decode_hex<const N: usize>(hex: &str) -> [u8; N] {
        assert_eq!(hex.len(), N * 2);
        let mut out = [0u8; N];
        for (index, byte) in out.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&hex[index * 2..index * 2 + 2], 16).unwrap();
        }
        out
    }

    // RFC 8032, test vector 1: empty message.
    #[test]
    fn verifies_rfc8032_ed25519_known_answer() {
        let public_key = decode_hex::<32>(
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        );
        let signature = decode_hex::<64>(
            concat!(
                "e5564300c360ac729086e2cc806e828a",
                "84877f1eb8e5d974d873e06522490155",
                "5fb8821590a33bacc61e39701cf9b46b",
                "d25bf5f0595bbe24655141438e7a100b"
            ),
        );
        assert_eq!(verify_ed25519(&public_key, b"", &signature), Ok(()));
    }

    #[test]
    fn rejects_modified_message_and_signature() {
        let public_key = decode_hex::<32>(
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        );
        let signature = decode_hex::<64>(
            concat!(
                "e5564300c360ac729086e2cc806e828a",
                "84877f1eb8e5d974d873e06522490155",
                "5fb8821590a33bacc61e39701cf9b46b",
                "d25bf5f0595bbe24655141438e7a100b"
            ),
        );
        assert_eq!(
            verify_ed25519(&public_key, b"tampered", &signature),
            Err(OwnerApprovalError::InvalidSignature),
        );
        let mut changed = signature;
        changed[0] ^= 1;
        assert_eq!(
            verify_ed25519(&public_key, b"", &changed),
            Err(OwnerApprovalError::InvalidSignature),
        );
    }
}
