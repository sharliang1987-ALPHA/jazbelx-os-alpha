//! Typed Guardian admission verification using the existing platform owner root,
//! trusted clock, Ed25519 provider contract, and rollback-resistant nonce ledger.
//!
//! This module creates no key store and does not grant process-execution authority.
//! It only authenticates and consumes the one-use build admission.
use super::{
    OwnerApprovalClock, OwnerApprovalError, OwnerApprovalNonceLedger,
    OwnerApprovalSignatureVerifier, PlatformOwnerRootKey,
};

const BUILD_ADMISSION_DOMAIN: &[u8] =
    b"JAZBELX-ALPHA-BUILD-EXECUTION-ADMISSION-V1\0";
const MAX_BUILD_ADMISSION_VALIDITY_SECONDS: u64 = 300;

pub(crate) struct BuildExecutionAdmission {
    authority_id: String,
    key_id: String,
    issued_at_unix: u64,
    expires_at_unix: u64,
    nonce: [u8; 32],
    signed_message: Vec<u8>,
    signature: [u8; 64],
}

impl BuildExecutionAdmission {
    pub(crate) fn from_canonical_envelope(
        authority_id: String,
        key_id: String,
        issued_at_unix: u64,
        expires_at_unix: u64,
        nonce: [u8; 32],
        signed_message: Vec<u8>,
        signature: [u8; 64],
    ) -> Result<Self, OwnerApprovalError> {
        if !valid_identity(&authority_id) || !valid_identity(&key_id)
            || issued_at_unix == 0 || expires_at_unix <= issued_at_unix
            || expires_at_unix - issued_at_unix > MAX_BUILD_ADMISSION_VALIDITY_SECONDS
            || nonce.iter().all(|byte| *byte == 0)
            || !signed_message.starts_with(BUILD_ADMISSION_DOMAIN)
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        Ok(Self {
            authority_id, key_id, issued_at_unix, expires_at_unix,
            nonce, signed_message, signature,
        })
    }
}

fn valid_identity(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.as_bytes()[0].is_ascii_alphanumeric()
        && value.bytes().all(|byte| byte.is_ascii_alphanumeric()
            || byte == b'-' || byte == b'_' || byte == b'.')
}

/// Authenticates a one-use build admission against the platform-pinned owner root.
/// A successful result means signature + trusted time + nonce consumption only.
/// Isolation enforcement and the execution supervisor remain separate gates.
pub(crate) struct VerifiedBuildExecutionAdmissionVerifier<S, C, N> {
    expected_authority_id: String,
    pinned_root: PlatformOwnerRootKey,
    signature: S,
    clock: C,
    nonce_ledger: N,
}

impl<S, C, N> VerifiedBuildExecutionAdmissionVerifier<S, C, N> {
    pub(crate) fn new(
        expected_authority_id: String,
        pinned_root: PlatformOwnerRootKey,
        signature: S,
        clock: C,
        nonce_ledger: N,
    ) -> Result<Self, OwnerApprovalError> {
        if !valid_identity(&expected_authority_id) {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        Ok(Self { expected_authority_id, pinned_root, signature, clock, nonce_ledger })
    }

    pub(crate) fn verify_and_consume(
        &mut self,
        admission: &BuildExecutionAdmission,
    ) -> Result<(), OwnerApprovalError>
    where
        S: OwnerApprovalSignatureVerifier,
        C: OwnerApprovalClock,
        N: OwnerApprovalNonceLedger,
    {
        if admission.authority_id != self.expected_authority_id
            || admission.key_id != self.pinned_root.key_id()
        {
            return Err(OwnerApprovalError::WrongOperation);
        }
        self.signature.verify(
            &self.pinned_root, &admission.signed_message, &admission.signature,
        )?;
        let now = self.clock.unix_time_seconds()?;
        if now < admission.issued_at_unix || now >= admission.expires_at_unix {
            return Err(OwnerApprovalError::Expired);
        }
        self.nonce_ledger.consume_once(self.pinned_root.key_id(), &admission.nonce)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, atomic::{AtomicUsize, Ordering}};

    fn root_pin() -> PlatformOwnerRootKey {
        let public_key = [7u8; 32];
        let digest_hex = crate::artifact_verifier::kernel_sha256_bytes(&public_key).unwrap();
        let mut digest = [0u8; 32];
        for (index, byte) in digest.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16).unwrap();
        }
        PlatformOwnerRootKey::from_platform_image("owner-root-01".into(), public_key, digest).unwrap()
    }

    fn admission() -> BuildExecutionAdmission {
        let mut message = BUILD_ADMISSION_DOMAIN.to_vec();
        message.extend_from_slice(b"{\"schema_version\":1}");
        BuildExecutionAdmission::from_canonical_envelope(
            "guardian".into(), "owner-root-01".into(), 1000, 1100,
            [3u8; 32], message, [9u8; 64],
        ).unwrap()
    }

    struct TestSignature { accepted: bool, calls: Arc<AtomicUsize> }
    unsafe impl OwnerApprovalSignatureVerifier for TestSignature {
        fn verify(
            &mut self, root: &PlatformOwnerRootKey, message: &[u8], signature: &[u8; 64],
        ) -> Result<(), OwnerApprovalError> {
            self.calls.fetch_add(1, Ordering::SeqCst);
            assert_eq!(root.key_id(), "owner-root-01");
            assert!(message.starts_with(BUILD_ADMISSION_DOMAIN));
            if self.accepted && signature == &[9u8; 64] { Ok(()) }
            else { Err(OwnerApprovalError::InvalidSignature) }
        }
    }

    struct TestClock(u64);
    impl OwnerApprovalClock for TestClock {
        fn unix_time_seconds(&mut self) -> Result<u64, OwnerApprovalError> { Ok(self.0) }
    }

    struct TestLedger { calls: Arc<AtomicUsize>, replay: bool }
    unsafe impl OwnerApprovalNonceLedger for TestLedger {
        fn consume_once(
            &mut self, key_id: &str, nonce: &[u8; 32],
        ) -> Result<(), OwnerApprovalError> {
            self.calls.fetch_add(1, Ordering::SeqCst);
            assert_eq!(key_id, "owner-root-01");
            assert_eq!(nonce, &[3u8; 32]);
            if self.replay { Err(OwnerApprovalError::Replay) } else { Ok(()) }
        }
    }

    fn verifier(
        accepted: bool, now: u64, replay: bool,
        signature_calls: Arc<AtomicUsize>, ledger_calls: Arc<AtomicUsize>,
    ) -> VerifiedBuildExecutionAdmissionVerifier<TestSignature, TestClock, TestLedger> {
        VerifiedBuildExecutionAdmissionVerifier::new(
            "guardian".into(), root_pin(),
            TestSignature { accepted, calls: signature_calls },
            TestClock(now),
            TestLedger { calls: ledger_calls, replay },
        ).unwrap()
    }

    #[test]
    fn verifies_signature_time_and_consumes_nonce_once() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission()), Ok(()));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 1);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn rejects_wrong_authority_or_key_before_signature() {
        let mut value = admission();
        value.authority_id = "other-authority".into();
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&value), Err(OwnerApprovalError::WrongOperation));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 0);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_invalid_signature_before_clock_or_nonce() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(false, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::InvalidSignature));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 1);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_future_and_expired_admissions_before_nonce_consumption() {
        for now in [999, 1100] {
            let signature_calls = Arc::new(AtomicUsize::new(0));
            let ledger_calls = Arc::new(AtomicUsize::new(0));
            let mut verifier = verifier(true, now, false, signature_calls, ledger_calls.clone());
            assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::Expired));
            assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
        }
    }

    #[test]
    fn propagates_durable_nonce_replay_denial() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, true, signature_calls, ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::Replay));
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn constructor_rejects_wrong_domain_zero_nonce_and_long_validity() {
        let mut wrong_domain = b"WRONG-DOMAIN".to_vec();
        wrong_domain.extend_from_slice(b"payload");
        assert!(BuildExecutionAdmission::from_canonical_envelope(
            "guardian".into(), "owner-root-01".into(), 1000, 1100,
            [3u8; 32], wrong_domain, [9u8; 64],
        ).is_err());
        assert!(BuildExecutionAdmission::from_canonical_envelope(
            "guardian".into(), "owner-root-01".into(), 1000, 1100,
            [0u8; 32], admission().signed_message, [9u8; 64],
        ).is_err());
        assert!(BuildExecutionAdmission::from_canonical_envelope(
            "guardian".into(), "owner-root-01".into(), 1000, 1301,
            [3u8; 32], admission().signed_message, [9u8; 64],
        ).is_err());
    }
}
