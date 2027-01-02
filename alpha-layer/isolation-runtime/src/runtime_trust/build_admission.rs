//! Typed Guardian admission verification using the existing platform owner root,
//! trusted clock, Ed25519 provider contract, and rollback-resistant nonce ledger.
//!
//! Claims are extracted from the exact canonical signed JSON bytes. Callers
//! cannot supply detached expiry, authority, or nonce values.
use super::{
    OwnerApprovalClock, OwnerApprovalError, OwnerApprovalNonceLedger,
    OwnerApprovalSignatureVerifier, PlatformOwnerRootKey,
};
use serde_json::Value;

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
    pub(crate) fn from_signed_message(
        signed_message: Vec<u8>,
        signature: [u8; 64],
    ) -> Result<Self, OwnerApprovalError> {
        let payload = signed_message.strip_prefix(BUILD_ADMISSION_DOMAIN)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?;
        let value: Value = serde_json::from_slice(payload)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
        let canonical = serde_json::to_vec(&value)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
        if canonical.as_slice() != payload {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let object = value.as_object().ok_or(OwnerApprovalError::InvalidEnvelope)?;
        const REQUIRED: &[&str] = &[
            "schema_version", "decision", "admission_id", "request_sha256",
            "policy_revision", "authority", "issued_at", "expires_at", "nonce",
            "runtime", "toolchain", "resources", "workspace", "network",
            "capabilities", "artifact_policy",
        ];
        if object.len() != REQUIRED.len() || REQUIRED.iter().any(|key| !object.contains_key(*key)) {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        if object.get("schema_version").and_then(Value::as_u64) != Some(1)
            || object.get("decision").and_then(Value::as_str) != Some("admit")
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let authority = object.get("authority").and_then(Value::as_object)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if authority.len() != 3
            || authority.get("algorithm").and_then(Value::as_str) != Some("Ed25519")
        {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let authority_id = authority.get("authority_id").and_then(Value::as_str)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?.to_owned();
        let key_id = authority.get("key_id").and_then(Value::as_str)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?.to_owned();
        if !valid_identity(&authority_id) || !valid_identity(&key_id) {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let issued_at_unix = object.get("issued_at").and_then(Value::as_u64)
            .filter(|value| *value > 0).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        let expires_at_unix = object.get("expires_at").and_then(Value::as_u64)
            .filter(|value| *value > issued_at_unix
                && *value - issued_at_unix <= MAX_BUILD_ADMISSION_VALIDITY_SECONDS)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?;
        let nonce_text = object.get("nonce").and_then(Value::as_str)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?;
        let nonce = decode_nonce(nonce_text)?;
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

fn decode_nonce(value: &str) -> Result<[u8; 32], OwnerApprovalError> {
    if value.len() != 64 || !value.bytes().all(|byte| byte.is_ascii_digit()
        || (b'a'..=b'f').contains(&byte))
    {
        return Err(OwnerApprovalError::InvalidEnvelope);
    }
    let mut nonce = [0u8; 32];
    for (index, byte) in nonce.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&value[index * 2..index * 2 + 2], 16)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
    }
    if nonce.iter().all(|byte| *byte == 0) {
        return Err(OwnerApprovalError::InvalidEnvelope);
    }
    Ok(nonce)
}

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
        let value = serde_json::json!({
            "schema_version": 1, "decision": "admit", "admission_id": "adm-001",
            "request_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "policy_revision": "guardian-policy-v1",
            "authority": {"authority_id": "guardian", "key_id": "owner-root-01", "algorithm": "Ed25519"},
            "issued_at": 1000, "expires_at": 1100,
            "nonce": "0303030303030303030303030303030303030303030303030303030303030303",
            "runtime": {}, "toolchain": {}, "resources": {}, "workspace": {},
            "network": {}, "capabilities": [], "artifact_policy": {}
        });
        let mut message = BUILD_ADMISSION_DOMAIN.to_vec();
        message.extend_from_slice(&serde_json::to_vec(&value).unwrap());
        BuildExecutionAdmission::from_signed_message(message, [9u8; 64]).unwrap()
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
    fn rejects_wrong_authority_before_signature() {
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
    fn rejects_invalid_signature_before_nonce() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(false, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::InvalidSignature));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 1);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_future_and_expired_admissions_before_nonce() {
        for now in [999, 1100] {
            let signature_calls = Arc::new(AtomicUsize::new(0));
            let ledger_calls = Arc::new(AtomicUsize::new(0));
            let mut verifier = verifier(true, now, false, signature_calls, ledger_calls.clone());
            assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::Expired));
            assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
        }
    }

    #[test]
    fn propagates_nonce_replay_denial() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, true, signature_calls, ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission()), Err(OwnerApprovalError::Replay));
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 1);
    }

    #[test]
    fn parser_rejects_duplicate_and_noncanonical_json() {
        let mut duplicate = BUILD_ADMISSION_DOMAIN.to_vec();
        duplicate.extend_from_slice(br#"{"schema_version":1,"schema_version":1}"#);
        assert!(BuildExecutionAdmission::from_signed_message(duplicate, [9u8; 64]).is_err());

        let mut trailing_space = BUILD_ADMISSION_DOMAIN.to_vec();
        trailing_space.extend_from_slice(b"{\"schema_version\":1} ");
        assert!(BuildExecutionAdmission::from_signed_message(trailing_space, [9u8; 64]).is_err());
    }
}
