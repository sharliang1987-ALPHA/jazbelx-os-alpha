//! Runtime-only facade for publisher trust administration.
//!
//! Components never receive this authority or its administration APIs. Owner
//! approvals are verified and consumed by a composed platform verifier.
//! Concrete cryptographic, trusted-clock, and rollback-resistant nonce providers
//! are not included, so administration remains unavailable until they are reviewed.

use alpha_native_storage::{StorageBackend, StorageNamespace};

use crate::signature::{
    verify_component_signature, MonotonicTrustAnchor, PersistentTrustStoreError,
    PersistentTrustedKeyStore, SignatureVerification, SignatureVerificationError,
};

const MAX_OWNER_APPROVAL_BYTES: usize = 4096;
const OWNER_APPROVAL_MAGIC: &[u8; 8] = b"ALPHAOWN";
const OWNER_APPROVAL_VERSION: u16 = 1;
const OWNER_NONCE_BYTES: usize = 32;
const OWNER_SIGNATURE_BYTES: usize = 64;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum TrustAdminOperation {
    ProvisionPublisher { key_id: String, public_key_sha256: String },
    RevokePublisher { key_id: String },
}

/// Canonically parsed, operation-bound approval. The signed bytes are exactly
/// the prefix ending after expiry; the final 64 bytes are the Ed25519 signature.
pub(crate) struct OwnerApprovalEnvelope {
    operation: TrustAdminOperation,
    nonce: [u8; OWNER_NONCE_BYTES],
    expires_at_unix: u64,
    signed_message: Vec<u8>,
    signature: [u8; OWNER_SIGNATURE_BYTES],
}

impl OwnerApprovalEnvelope {
    fn parse(
        input: &[u8],
        expected: &TrustAdminOperation,
    ) -> Result<Self, OwnerApprovalError> {
        if input.len() < 8 + 2 + 1 + 1 + 1 + OWNER_NONCE_BYTES + 8 + OWNER_SIGNATURE_BYTES
            || input.len() > MAX_OWNER_APPROVAL_BYTES
            || &input[..8] != OWNER_APPROVAL_MAGIC
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut cursor = 8usize;
        let version = take_u16(input, &mut cursor)?;
        if version != OWNER_APPROVAL_VERSION {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let operation_code = take_u8(input, &mut cursor)?;
        let key_len = take_u8(input, &mut cursor)? as usize;
        if key_len == 0 || key_len > 96 {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let key_bytes = take(input, &mut cursor, key_len)?;
        if !key_bytes[0].is_ascii_lowercase()
            || !key_bytes.iter().all(|b| b.is_ascii_lowercase()
                || b.is_ascii_digit() || *b == b'-' || *b == b'_' || *b == b'.')
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let key_id = std::str::from_utf8(key_bytes)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?.to_owned();
        let operation = match operation_code {
            1 => {
                let digest = take(input, &mut cursor, 32)?;
                TrustAdminOperation::ProvisionPublisher {
                    key_id,
                    public_key_sha256: encode_hex(digest),
                }
            }
            2 => TrustAdminOperation::RevokePublisher { key_id },
            _ => return Err(OwnerApprovalError::InvalidEnvelope),
        };
        if &operation != expected {
            return Err(OwnerApprovalError::WrongOperation);
        }
        let nonce_slice = take(input, &mut cursor, OWNER_NONCE_BYTES)?;
        if nonce_slice.iter().all(|byte| *byte == 0) {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut nonce = [0u8; OWNER_NONCE_BYTES];
        nonce.copy_from_slice(nonce_slice);
        let expires_at_unix = take_u64(input, &mut cursor)?;
        if expires_at_unix == 0 {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let signed_end = cursor;
        let signature_slice = take(input, &mut cursor, OWNER_SIGNATURE_BYTES)?;
        if cursor != input.len() {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut signature = [0u8; OWNER_SIGNATURE_BYTES];
        signature.copy_from_slice(signature_slice);
        Ok(Self {
            operation,
            nonce,
            expires_at_unix,
            signed_message: input[..signed_end].to_vec(),
            signature,
        })
    }

    pub(crate) fn operation(&self) -> &TrustAdminOperation { &self.operation }
    pub(crate) fn nonce(&self) -> &[u8; OWNER_NONCE_BYTES] { &self.nonce }
    pub(crate) fn expires_at_unix(&self) -> u64 { self.expires_at_unix }
    pub(crate) fn signed_message(&self) -> &[u8] { &self.signed_message }
    pub(crate) fn signature(&self) -> &[u8; OWNER_SIGNATURE_BYTES] { &self.signature }
}

fn take<'a>(input: &'a [u8], cursor: &mut usize, count: usize)
    -> Result<&'a [u8], OwnerApprovalError>
{
    let end = cursor.checked_add(count).ok_or(OwnerApprovalError::InvalidEnvelope)?;
    let value = input.get(*cursor..end).ok_or(OwnerApprovalError::InvalidEnvelope)?;
    *cursor = end;
    Ok(value)
}
fn take_u8(input: &[u8], cursor: &mut usize) -> Result<u8, OwnerApprovalError> {
    Ok(take(input, cursor, 1)?[0])
}
fn take_u16(input: &[u8], cursor: &mut usize) -> Result<u16, OwnerApprovalError> {
    let bytes = take(input, cursor, 2)?;
    Ok(u16::from_be_bytes([bytes[0], bytes[1]]))
}
fn take_u64(input: &[u8], cursor: &mut usize) -> Result<u64, OwnerApprovalError> {
    let bytes = take(input, cursor, 8)?;
    Ok(u64::from_be_bytes(bytes.try_into().map_err(|_| OwnerApprovalError::InvalidEnvelope)?))
}
fn encode_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        out.push(HEX[(byte >> 4) as usize] as char);
        out.push(HEX[(byte & 0x0f) as usize] as char);
    }
    out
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

const OWNER_APPROVAL_DOMAIN: &[u8] = b"JAZBELX-ALPHA-PLATFORM-OWNER-APPROVAL-V1\0";

const OWNER_ROOT_MANIFEST_MAGIC: &[u8; 8] = b"ALPHAROT";
const OWNER_ROOT_MANIFEST_VERSION: u16 = 1;
const OWNER_ROOT_MANIFEST_DOMAIN: &[u8] = b"JAZBELX-ALPHA-OWNER-ROOT-MANIFEST-V1\0";

/// Canonical manifest authenticated by the installation root embedded in the
/// platform image. The manifest is data, never authority by itself.
struct OwnerRootManifest {
    key_id: String,
    public_key: [u8; 32],
    signed_message: Vec<u8>,
    signature: [u8; 64],
}

impl OwnerRootManifest {
    fn parse(input: &[u8]) -> Result<Self, OwnerApprovalError> {
        const FIXED: usize = 8 + 2 + 1 + 1 + 32 + 64;
        if input.len() < FIXED || input.len() > 256 || &input[..8] != OWNER_ROOT_MANIFEST_MAGIC {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut cursor = 8usize;
        if take_u16(input, &mut cursor)? != OWNER_ROOT_MANIFEST_VERSION {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let key_len = take_u8(input, &mut cursor)? as usize;
        if key_len == 0 || key_len > 96 {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let key_bytes = take(input, &mut cursor, key_len)?;
        if !key_bytes[0].is_ascii_lowercase()
            || !key_bytes.iter().all(|b| b.is_ascii_lowercase()
                || b.is_ascii_digit() || *b == b'-' || *b == b'_' || *b == b'.')
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let key_id = std::str::from_utf8(key_bytes)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?.to_owned();
        let key = take(input, &mut cursor, 32)?;
        let mut public_key = [0u8; 32];
        public_key.copy_from_slice(key);
        let signed_end = cursor;
        let sig = take(input, &mut cursor, 64)?;
        if cursor != input.len() {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut signature = [0u8; 64];
        signature.copy_from_slice(sig);
        Ok(Self {
            key_id,
            public_key,
            signed_message: input[..signed_end].to_vec(),
            signature,
        })
    }
}

/// Verifies a root manifest using a separate installation authority whose
/// public key is embedded in the verified platform image.
///
/// # Safety
/// Implementors must perform real signature verification against that fixed
/// installation key; they must not accept a key supplied by the manifest.
#[cfg(test)]
pub(crate) unsafe trait InstallationManifestVerifier: Send {
    fn verify_installation_signature(
        &mut self,
        domain_separated_message: &[u8],
        signature: &[u8; 64],
    ) -> Result<(), OwnerApprovalError>;
}

/// The only intended constructor path for the platform owner pin: authenticate
/// an immutable image manifest first, then derive the pin from its exact bytes.
/// No environment variable, component, trust-store entry, or runtime API may
/// provide either the installation root or the resulting owner key.
#[cfg(test)]
pub(crate) struct PlatformOwnerRootBootstrap<V: InstallationManifestVerifier> {
    installation_verifier: V,
}

#[cfg(test)]
impl<V: InstallationManifestVerifier> PlatformOwnerRootBootstrap<V> {
    pub(crate) fn new(installation_verifier: V) -> Self {
        Self { installation_verifier }
    }

    pub(crate) fn authenticate_manifest(
        &mut self,
        manifest_bytes: &[u8],
    ) -> Result<PlatformOwnerRootKey, OwnerApprovalError> {
        let manifest = OwnerRootManifest::parse(manifest_bytes)?;
        let mut message = Vec::with_capacity(
            OWNER_ROOT_MANIFEST_DOMAIN.len().saturating_add(manifest.signed_message.len()),
        );
        message.extend_from_slice(OWNER_ROOT_MANIFEST_DOMAIN);
        message.extend_from_slice(&manifest.signed_message);
        self.installation_verifier.verify_installation_signature(
            &message, &manifest.signature,
        )?;
        let digest_hex = crate::artifact_verifier::kernel_sha256_bytes(&manifest.public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)?;
        let mut digest = [0u8; 32];
        for (index, byte) in digest.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16)
                .map_err(|_| OwnerApprovalError::ProviderUnavailable)?;
        }
        PlatformOwnerRootKey::from_platform_image(
            manifest.key_id, manifest.public_key, digest,
        )
    }
}

/// A root-key pin compiled into or authenticated by the platform image.
/// The key material is never parsed from an approval envelope or component.
///
/// Construction is crate-private: only platform bootstrap code may create a pin
/// from its immutable image manifest. The expected digest must itself be bound
/// by the verified platform image; a runtime-provided digest is not sufficient.
pub(crate) struct PlatformOwnerRootKey {
    key_id: String,
    public_key: [u8; 32],
    sha256: [u8; 32],
}

impl PlatformOwnerRootKey {
    fn from_platform_image(
        key_id: String,
        public_key: [u8; 32],
        image_pinned_sha256: [u8; 32],
    ) -> Result<Self, OwnerApprovalError> {
        if key_id.is_empty() || key_id.len() > 96
            || !key_id.as_bytes()[0].is_ascii_lowercase()
            || !key_id.bytes().all(|byte| byte.is_ascii_lowercase()
                || byte.is_ascii_digit() || byte == b'-' || byte == b'_' || byte == b'.')
        {
            return Err(OwnerApprovalError::ProviderUnavailable);
        }
        let actual = crate::artifact_verifier::kernel_sha256_bytes(&public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)?;
        let expected = encode_hex(&image_pinned_sha256);
        if actual != expected {
            return Err(OwnerApprovalError::ProviderUnavailable);
        }
        Ok(Self { key_id, public_key, sha256: image_pinned_sha256 })
    }

    #[cfg(test)]
    pub(crate) fn test_only_from_parts(
        key_id: String,
        public_key: [u8; 32],
        image_pinned_sha256: [u8; 32],
    ) -> Result<Self, OwnerApprovalError> {
        Self::from_platform_image(key_id, public_key, image_pinned_sha256)
    }

    pub(crate) fn key_id(&self) -> &str { &self.key_id }
    pub(crate) fn public_key(&self) -> &[u8; 32] { &self.public_key }
    pub(crate) fn sha256(&self) -> &[u8; 32] { &self.sha256 }
}

/// Ed25519 (or equivalent reviewed provider) verifies against the exact key
/// bytes carried by the platform-created pin, never by resolving caller input.
///
/// # Safety
/// Implementors guarantee cryptographically sound signature verification.
pub(crate) unsafe trait OwnerApprovalSignatureVerifier: Send {
    fn verify(&mut self, pinned_root: &PlatformOwnerRootKey, message: &[u8],
        signature: &[u8; OWNER_SIGNATURE_BYTES]) -> Result<(), OwnerApprovalError>;
}

/// Supplies authenticated wall-clock time. It must fail closed when time is
/// unavailable or has moved backwards beyond its trusted policy.
pub(crate) trait OwnerApprovalClock: Send {
    fn unix_time_seconds(&mut self) -> Result<u64, OwnerApprovalError>;
}

/// Atomically and durably consumes a nonce in the platform-owner namespace.
///
/// # Safety
/// Implementors guarantee crash consistency and rollback resistance across
/// reboot, restore, and concurrent callers. In-memory sets are not sufficient.
pub(crate) unsafe trait OwnerApprovalNonceLedger: Send {
    fn consume_once(&mut self, owner_key_id: &str, nonce: &[u8; OWNER_NONCE_BYTES])
        -> Result<(), OwnerApprovalError>;
}

/// Runtime-only composition boundary. It is never exposed to component code.
pub(crate) trait PlatformOwnerApprovalVerifier: Send {
    fn verify_and_consume(
        &mut self,
        approval: &OwnerApprovalEnvelope,
    ) -> Result<(), OwnerApprovalError>;
}

/// Composes independent security providers in a strict order:
/// signature -> trusted expiry -> durable nonce consumption.
/// A nonce is never consumed for an unauthenticated or expired envelope.
pub(crate) struct VerifiedOwnerApprovalVerifier<S, C, N> {
    pinned_root: PlatformOwnerRootKey,
    signature: S,
    clock: C,
    nonce_ledger: N,
}

impl<S, C, N> VerifiedOwnerApprovalVerifier<S, C, N> {
    pub(crate) fn new(pinned_root: PlatformOwnerRootKey, signature: S, clock: C, nonce_ledger: N) -> Self {
        Self { pinned_root, signature, clock, nonce_ledger }
    }
}

impl<S, C, N> PlatformOwnerApprovalVerifier for VerifiedOwnerApprovalVerifier<S, C, N>
where
    S: OwnerApprovalSignatureVerifier,
    C: OwnerApprovalClock,
    N: OwnerApprovalNonceLedger,
{
    fn verify_and_consume(
        &mut self,
        approval: &OwnerApprovalEnvelope,
    ) -> Result<(), OwnerApprovalError> {
        let mut message = Vec::with_capacity(OWNER_APPROVAL_DOMAIN.len()
            .saturating_add(approval.signed_message().len()));
        message.extend_from_slice(OWNER_APPROVAL_DOMAIN);
        message.extend_from_slice(approval.signed_message());
        self.signature.verify(&self.pinned_root, &message, approval.signature())?;
        let now = self.clock.unix_time_seconds()?;
        if now == 0 || now >= approval.expires_at_unix() {
            return Err(OwnerApprovalError::Expired);
        }
        self.nonce_ledger.consume_once(self.pinned_root.key_id(), approval.nonce())
    }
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
        Ok(Self { store: PersistentTrustedKeyStore::open(backend, namespace, anchor)? })
    }

    pub(crate) fn provision_publisher<V: PlatformOwnerApprovalVerifier>(
        &mut self,
        verifier: &mut V,
        key_id: &str,
        public_key: &[u8],
        signed_envelope: &[u8],
    ) -> Result<(), OwnerApprovalError> {
        if signed_envelope.len() > MAX_OWNER_APPROVAL_BYTES {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let digest = crate::artifact_verifier::kernel_sha256_bytes(public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)?;
        let operation = TrustAdminOperation::ProvisionPublisher {
            key_id: key_id.to_owned(),
            public_key_sha256: digest,
        };
        let approval = OwnerApprovalEnvelope::parse(signed_envelope, &operation)?;
        verifier.verify_and_consume(&approval)?;
        self.store.register_ed25519(key_id, public_key)
            .map_err(|_| OwnerApprovalError::ProviderUnavailable)
    }

    pub(crate) fn revoke_publisher<V: PlatformOwnerApprovalVerifier>(
        &mut self,
        verifier: &mut V,
        key_id: &str,
        signed_envelope: &[u8],
    ) -> Result<(), OwnerApprovalError> {
        if signed_envelope.len() > MAX_OWNER_APPROVAL_BYTES {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let operation = TrustAdminOperation::RevokePublisher { key_id: key_id.to_owned() };
        let approval = OwnerApprovalEnvelope::parse(signed_envelope, &operation)?;
        verifier.verify_and_consume(&approval)?;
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
        let keys = self.store.load().map_err(|_| SignatureVerificationError::TrustStateUnavailable)?;
        verify_component_signature(&keys, key_id, artifact_sha256, component_id,
            component_version, signature)
    }
}

// The concrete Ed25519 provider is staged in runtime_trust/crypto.rs but is
// intentionally not compiled until the installation key ceremony and lockfile
// update are completed. Owner-root administration remains unavailable.

#[cfg(test)]
mod tests {
    use super::*;

    fn revoke_envelope(key_id: &[u8]) -> Vec<u8> {
        let mut bytes = Vec::new();
        bytes.extend_from_slice(OWNER_APPROVAL_MAGIC);
        bytes.extend_from_slice(&OWNER_APPROVAL_VERSION.to_be_bytes());
        bytes.push(2);
        bytes.push(key_id.len() as u8);
        bytes.extend_from_slice(key_id);
        bytes.extend_from_slice(&[1u8; OWNER_NONCE_BYTES]);
        bytes.extend_from_slice(&1234u64.to_be_bytes());
        bytes.extend_from_slice(&[9u8; OWNER_SIGNATURE_BYTES]);
        bytes
    }

    #[test]
    fn canonical_revoke_envelope_parses_and_preserves_exact_signed_prefix() {
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        assert_eq!(parsed.operation(), &expected);
        assert_eq!(parsed.expires_at_unix(), 1234);
        assert_eq!(parsed.nonce(), &[1u8; OWNER_NONCE_BYTES]);
        assert_eq!(parsed.signature(), &[9u8; OWNER_SIGNATURE_BYTES]);
        assert_eq!(parsed.signed_message(), &input[..input.len() - OWNER_SIGNATURE_BYTES]);
    }

    #[test]
    fn parser_rejects_trailing_bytes_wrong_operation_and_zero_nonce() {
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let mut trailing = revoke_envelope(b"publisher-a");
        trailing.push(0);
        assert_eq!(OwnerApprovalEnvelope::parse(&trailing, &expected).err(),
            Some(OwnerApprovalError::InvalidEnvelope));
        assert_eq!(OwnerApprovalEnvelope::parse(&revoke_envelope(b"publisher-b"), &expected).err(),
            Some(OwnerApprovalError::WrongOperation));
        let mut zero_nonce = revoke_envelope(b"publisher-a");
        let nonce_start = 8 + 2 + 1 + 1 + b"publisher-a".len();
        zero_nonce[nonce_start..nonce_start + OWNER_NONCE_BYTES].fill(0);
        assert_eq!(OwnerApprovalEnvelope::parse(&zero_nonce, &expected).err(),
            Some(OwnerApprovalError::InvalidEnvelope));
    }

    struct RejectingVerifier;
    impl PlatformOwnerApprovalVerifier for RejectingVerifier {
        fn verify_and_consume(&mut self, approval: &OwnerApprovalEnvelope)
            -> Result<(), OwnerApprovalError> {
            let _ = (approval.operation(), approval.nonce(), approval.expires_at_unix(),
                approval.signed_message(), approval.signature());
            Err(OwnerApprovalError::InvalidSignature)
        }
    }


    fn test_root_pin() -> PlatformOwnerRootKey {
        let public_key = [7u8; 32];
        let digest_hex = crate::artifact_verifier::kernel_sha256_bytes(&public_key).unwrap();
        let mut digest = [0u8; 32];
        for (index, byte) in digest.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16).unwrap();
        }
        PlatformOwnerRootKey::test_only_from_parts(
            "platform-root-1".into(), public_key, digest,
        ).unwrap()
    }

    struct AcceptingSignature;
    unsafe impl OwnerApprovalSignatureVerifier for AcceptingSignature {
        fn verify(&mut self, pinned_root: &PlatformOwnerRootKey, message: &[u8], signature: &[u8; OWNER_SIGNATURE_BYTES])
            -> Result<(), OwnerApprovalError> {
            assert_eq!(pinned_root.key_id(), "platform-root-1");
            assert_eq!(pinned_root.public_key(), &[7u8; 32]);
            assert_eq!(pinned_root.sha256().len(), 32);
            assert!(message.starts_with(OWNER_APPROVAL_DOMAIN));
            if signature == &[9u8; OWNER_SIGNATURE_BYTES] { Ok(()) }
            else { Err(OwnerApprovalError::InvalidSignature) }
        }
    }
    struct FixedClock(u64);
    impl OwnerApprovalClock for FixedClock {
        fn unix_time_seconds(&mut self) -> Result<u64, OwnerApprovalError> { Ok(self.0) }
    }
    struct MemoryNonceLedger;
    unsafe impl OwnerApprovalNonceLedger for MemoryNonceLedger {
        fn consume_once(&mut self, _owner_key_id: &str, _nonce: &[u8; OWNER_NONCE_BYTES])
            -> Result<(), OwnerApprovalError> { Ok(()) }
    }

    #[test]
    fn composite_verifier_checks_domain_and_accepts_unexpired_approval() {
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        let mut verifier = VerifiedOwnerApprovalVerifier::new(
            test_root_pin(), AcceptingSignature, FixedClock(1000), MemoryNonceLedger,
        );
        assert_eq!(verifier.verify_and_consume(&parsed), Ok(()));
    }

    #[test]
    fn composite_verifier_rejects_bad_signature_before_clock_or_nonce_access() {
        struct RejectSignature;
        unsafe impl OwnerApprovalSignatureVerifier for RejectSignature {
            fn verify(&mut self, _pinned_root: &PlatformOwnerRootKey, _message: &[u8],
                _signature: &[u8; OWNER_SIGNATURE_BYTES]) -> Result<(), OwnerApprovalError> {
                Err(OwnerApprovalError::InvalidSignature)
            }
        }
        struct NeverReadClock;
        impl OwnerApprovalClock for NeverReadClock {
            fn unix_time_seconds(&mut self) -> Result<u64, OwnerApprovalError> {
                panic!("clock queried before signature authentication")
            }
        }
        struct NeverConsume;
        unsafe impl OwnerApprovalNonceLedger for NeverConsume {
            fn consume_once(&mut self, _owner_key_id: &str, _nonce: &[u8; OWNER_NONCE_BYTES])
                -> Result<(), OwnerApprovalError> { panic!("nonce consumed before signature authentication") }
        }
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        let mut verifier = VerifiedOwnerApprovalVerifier::new(
            test_root_pin(), RejectSignature, NeverReadClock, NeverConsume,
        );
        assert_eq!(verifier.verify_and_consume(&parsed), Err(OwnerApprovalError::InvalidSignature));
    }

    #[test]
    fn composite_verifier_rejects_expired_approval_before_nonce_consumption() {
        struct NeverConsume;
        unsafe impl OwnerApprovalNonceLedger for NeverConsume {
            fn consume_once(&mut self, _owner_key_id: &str, _nonce: &[u8; OWNER_NONCE_BYTES])
                -> Result<(), OwnerApprovalError> { panic!("expired approval consumed nonce") }
        }
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        let mut verifier = VerifiedOwnerApprovalVerifier::new(
            test_root_pin(), AcceptingSignature, FixedClock(1234), NeverConsume,
        );
        assert_eq!(verifier.verify_and_consume(&parsed), Err(OwnerApprovalError::Expired));
    }

    #[test]
    fn platform_root_pin_rejects_malformed_identity_and_wrong_image_digest() {
        let public_key = [7u8; 32];
        let digest_hex = crate::artifact_verifier::kernel_sha256_bytes(&public_key).unwrap();
        let mut digest = [0u8; 32];
        for (index, byte) in digest.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16).unwrap();
        }
        assert!(matches!(
            PlatformOwnerRootKey::test_only_from_parts("Platform-Root".into(), public_key, digest),
            Err(OwnerApprovalError::ProviderUnavailable)
        ));
        assert!(matches!(
            PlatformOwnerRootKey::test_only_from_parts("platform-root-1".into(), public_key, [0u8; 32]),
            Err(OwnerApprovalError::ProviderUnavailable)
        ));
    }

    #[test]
    fn zero_trusted_time_fails_closed_without_consuming_nonce() {
        struct NeverConsume;
        unsafe impl OwnerApprovalNonceLedger for NeverConsume {
            fn consume_once(&mut self, _owner_key_id: &str, _nonce: &[u8; OWNER_NONCE_BYTES])
                -> Result<(), OwnerApprovalError> { panic!("nonce consumed without trusted time") }
        }
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        let mut verifier = VerifiedOwnerApprovalVerifier::new(
            test_root_pin(), AcceptingSignature, FixedClock(0), NeverConsume,
        );
        assert_eq!(verifier.verify_and_consume(&parsed), Err(OwnerApprovalError::Expired));
    }

    #[test]
    fn nonce_ledger_replay_result_is_propagated_without_retry() {
        struct ReplayLedger;
        unsafe impl OwnerApprovalNonceLedger for ReplayLedger {
            fn consume_once(&mut self, owner_key_id: &str, _nonce: &[u8; OWNER_NONCE_BYTES])
                -> Result<(), OwnerApprovalError> {
                assert_eq!(owner_key_id, "platform-root-1");
                Err(OwnerApprovalError::Replay)
            }
        }
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        let mut verifier = VerifiedOwnerApprovalVerifier::new(
            test_root_pin(), AcceptingSignature, FixedClock(1000), ReplayLedger,
        );
        assert_eq!(verifier.verify_and_consume(&parsed), Err(OwnerApprovalError::Replay));
    }

    fn owner_root_manifest() -> Vec<u8> {
        let key_id = b"platform-root-1";
        let mut bytes = Vec::new();
        bytes.extend_from_slice(OWNER_ROOT_MANIFEST_MAGIC);
        bytes.extend_from_slice(&OWNER_ROOT_MANIFEST_VERSION.to_be_bytes());
        bytes.push(key_id.len() as u8);
        bytes.extend_from_slice(key_id);
        bytes.extend_from_slice(&[7u8; 32]);
        bytes.extend_from_slice(&[0xA5u8; 64]);
        bytes
    }

    struct AcceptInstallationManifest;
    unsafe impl InstallationManifestVerifier for AcceptInstallationManifest {
        fn verify_installation_signature(
            &mut self,
            message: &[u8],
            signature: &[u8; 64],
        ) -> Result<(), OwnerApprovalError> {
            let manifest = owner_root_manifest();
            let signed_end = manifest.len() - 64;
            let mut expected_message = OWNER_ROOT_MANIFEST_DOMAIN.to_vec();
            expected_message.extend_from_slice(&manifest[..signed_end]);
            if message == expected_message.as_slice()
                && signature == &[0xA5u8; 64]
            {
                Ok(())
            } else {
                Err(OwnerApprovalError::InvalidSignature)
            }
        }
    }

    #[test]
    fn bootstrap_authenticates_manifest_before_constructing_owner_pin() {
        let mut bootstrap = PlatformOwnerRootBootstrap::new(AcceptInstallationManifest);
        let pin = bootstrap.authenticate_manifest(&owner_root_manifest()).unwrap();
        assert_eq!(pin.key_id(), "platform-root-1");
        assert_eq!(pin.public_key(), &[7u8; 32]);
        assert_eq!(pin.sha256().len(), 32);
    }

    #[test]
    fn bootstrap_rejects_tampered_manifest_signature_and_trailing_data() {
        let mut bootstrap = PlatformOwnerRootBootstrap::new(AcceptInstallationManifest);
        let mut tampered = owner_root_manifest();
        let key_offset = 8 + 2 + 1 + b"platform-root-1".len();
        tampered[key_offset] ^= 1;
        assert_eq!(
            bootstrap.authenticate_manifest(&tampered).err(),
            Some(OwnerApprovalError::InvalidSignature),
        );
        let mut trailing = owner_root_manifest();
        trailing.push(0);
        assert_eq!(
            bootstrap.authenticate_manifest(&trailing).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );
        let mut malformed_id = owner_root_manifest();
        malformed_id[11] = b'P';
        assert_eq!(
            bootstrap.authenticate_manifest(&malformed_id).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );
    }

    #[test]
    fn bootstrap_rejects_wrong_magic_version_and_oversized_manifest() {
        let mut bootstrap = PlatformOwnerRootBootstrap::new(AcceptInstallationManifest);
        let mut wrong_magic = owner_root_manifest();
        wrong_magic[0] ^= 1;
        assert_eq!(
            bootstrap.authenticate_manifest(&wrong_magic).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );

        let mut wrong_version = owner_root_manifest();
        wrong_version[9] = 2;
        assert_eq!(
            bootstrap.authenticate_manifest(&wrong_version).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );

        let mut oversized = owner_root_manifest();
        oversized.resize(257, 0);
        assert_eq!(
            bootstrap.authenticate_manifest(&oversized).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );

        let mut truncated = owner_root_manifest();
        truncated.pop();
        assert_eq!(
            bootstrap.authenticate_manifest(&truncated).err(),
            Some(OwnerApprovalError::InvalidEnvelope),
        );
    }

    #[test]
    fn bootstrap_rejects_signature_not_bound_to_manifest() {
        let mut bootstrap = PlatformOwnerRootBootstrap::new(AcceptInstallationManifest);
        let mut wrong_signature = owner_root_manifest();
        let last = wrong_signature.len() - 1;
        wrong_signature[last] ^= 1;
        assert_eq!(
            bootstrap.authenticate_manifest(&wrong_signature).err(),
            Some(OwnerApprovalError::InvalidSignature),
        );
    }

    #[test]
    fn verifier_receives_structured_signed_approval() {
        let input = revoke_envelope(b"publisher-a");
        let expected = TrustAdminOperation::RevokePublisher { key_id: "publisher-a".into() };
        let parsed = OwnerApprovalEnvelope::parse(&input, &expected).unwrap();
        assert_eq!(RejectingVerifier.verify_and_consume(&parsed),
            Err(OwnerApprovalError::InvalidSignature));
    }
}

unsafe impl<B: StorageBackend + Send, A: MonotonicTrustAnchor> OwnerApprovalNonceLedger
    for RuntimeTrustAuthority<B, A>
{
    fn consume_once(
        &mut self,
        owner_key_id: &str,
        nonce: &[u8; OWNER_NONCE_BYTES],
    ) -> Result<(), OwnerApprovalError> {
        match self.store.consume_owner_nonce(owner_key_id, nonce) {
            Ok(()) => Ok(()),
            Err(PersistentTrustStoreError::Trust(crate::signature::TrustStoreError::DuplicateKey)) => {
                Err(OwnerApprovalError::Replay)
            }
            Err(_) => Err(OwnerApprovalError::ProviderUnavailable),
        }
    }
}

mod build_admission;
pub(crate) use build_admission::{BuildExecutionAdmission, BuildExecutionBindings, VerifiedBuildExecutionAdmissionVerifier};
