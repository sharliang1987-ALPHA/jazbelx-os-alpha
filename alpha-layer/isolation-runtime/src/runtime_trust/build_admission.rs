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

/// Independently measured build state. Values must come from the live request,
/// policy, runtime, toolchain and workspace—not from the signed envelope.
#[derive(Clone, Debug)]
pub(crate) struct BuildExecutionBindings {
    pub request_sha256: String,
    pub policy_revision: String,
    pub runtime_binary_sha256: String,
    pub runtime_protocol_version: u64,
    pub isolation_profile_id: String,
    pub runtime_evidence_sha256: String,
    pub toolchain_name: String,
    pub toolchain_version: String,
    pub target_triple: String,
    pub executable_sha256: String,
    pub sysroot_sha256: String,
    pub archive_sha256: String,
    pub cpu_quota_micros: u64,
    pub memory_max_bytes: u64,
    pub pids_max: u64,
    pub wall_time_seconds: u64,
    pub workspace_max_bytes: u64,
    pub workspace_id: String,
    pub source_sha256: String,
    pub output_policy_id: String,
    pub network_enabled: bool,
    pub egress_profile: String,
    pub capabilities: Vec<String>,
    pub max_artifact_bytes: u64,
    pub max_files: u64,
    pub allowed_relative_paths: Vec<String>,
}

impl BuildExecutionBindings {
    fn matches(&self, claims: &Value) -> bool {
        let expected = serde_json::json!({
            "request_sha256": self.request_sha256,
            "policy_revision": self.policy_revision,
            "runtime": {
                "binary_sha256": self.runtime_binary_sha256,
                "protocol_version": self.runtime_protocol_version,
                "isolation_profile_id": self.isolation_profile_id,
                "evidence_sha256": self.runtime_evidence_sha256
            },
            "toolchain": {
                "name": self.toolchain_name, "version": self.toolchain_version,
                "target_triple": self.target_triple,
                "executable_sha256": self.executable_sha256,
                "sysroot_sha256": self.sysroot_sha256,
                "archive_sha256": self.archive_sha256
            },
            "resources": {
                "cpu_quota_micros": self.cpu_quota_micros,
                "memory_max_bytes": self.memory_max_bytes, "pids_max": self.pids_max,
                "wall_time_seconds": self.wall_time_seconds,
                "workspace_max_bytes": self.workspace_max_bytes
            },
            "workspace": {
                "workspace_id": self.workspace_id, "source_sha256": self.source_sha256,
                "output_policy_id": self.output_policy_id
            },
            "network": { "enabled": self.network_enabled, "egress_profile": self.egress_profile },
            "capabilities": self.capabilities,
            "artifact_policy": {
                "max_artifact_bytes": self.max_artifact_bytes, "max_files": self.max_files,
                "allowed_relative_paths": self.allowed_relative_paths
            }
        });
        ["request_sha256", "policy_revision", "runtime", "toolchain", "resources",
         "workspace", "network", "capabilities", "artifact_policy"]
            .iter().all(|key| claims.get(*key) == expected.get(*key))
    }
}

pub(crate) struct BuildExecutionAdmission {
    authority_id: String,
    key_id: String,
    issued_at_unix: u64,
    expires_at_unix: u64,
    nonce: [u8; 32],
    signed_message: Vec<u8>,
    signature: [u8; 64],
    claims: Value,
}

impl BuildExecutionAdmission {
    pub(crate) fn from_canonical_envelope(
        envelope: &[u8],
    ) -> Result<Self, OwnerApprovalError> {
        if envelope.len() > 65_536 {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let mut value: Value = serde_json::from_slice(envelope)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
        let canonical_envelope = serde_json::to_vec(&value)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
        if canonical_envelope.as_slice() != envelope {
            return Err(OwnerApprovalError::InvalidEnvelope);
        }
        let object = value.as_object_mut().ok_or(OwnerApprovalError::InvalidEnvelope)?;
        let signature_text = object.get("signature_base64").and_then(Value::as_str)
            .ok_or(OwnerApprovalError::InvalidEnvelope)?.to_owned();
        object.remove("signature_base64");
        let signature = decode_signature_base64(&signature_text)?;
        let payload = serde_json::to_vec(&value)
            .map_err(|_| OwnerApprovalError::InvalidEnvelope)?;
        let mut signed_message = Vec::with_capacity(BUILD_ADMISSION_DOMAIN.len() + payload.len());
        signed_message.extend_from_slice(BUILD_ADMISSION_DOMAIN);
        signed_message.extend_from_slice(&payload);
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

        if !valid_id(object.get("admission_id").and_then(Value::as_str))
            || !valid_sha(object.get("request_sha256").and_then(Value::as_str))
            || !valid_id(object.get("policy_revision").and_then(Value::as_str))
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let runtime = object.get("runtime").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(runtime, &["binary_sha256", "protocol_version", "isolation_profile_id", "evidence_sha256"])
            || !valid_sha(runtime.get("binary_sha256").and_then(Value::as_str))
            || runtime.get("protocol_version").and_then(Value::as_u64) != Some(1)
            || !valid_id(runtime.get("isolation_profile_id").and_then(Value::as_str))
            || !valid_sha(runtime.get("evidence_sha256").and_then(Value::as_str))
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let toolchain = object.get("toolchain").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(toolchain, &["name", "version", "target_triple", "executable_sha256", "sysroot_sha256", "archive_sha256"])
            || !valid_id(toolchain.get("name").and_then(Value::as_str))
            || !valid_id(toolchain.get("version").and_then(Value::as_str))
            || !toolchain.get("target_triple").and_then(Value::as_str).is_some_and(|v| !v.is_empty() && v.len() <= 128)
            || !valid_sha(toolchain.get("executable_sha256").and_then(Value::as_str))
            || !valid_sha(toolchain.get("sysroot_sha256").and_then(Value::as_str))
            || !valid_sha(toolchain.get("archive_sha256").and_then(Value::as_str))
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let resources = object.get("resources").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(resources, &["cpu_quota_micros", "memory_max_bytes", "pids_max", "wall_time_seconds", "workspace_max_bytes"])
            || !bounded_u64(resources, "cpu_quota_micros", 1000, 100_000_000)
            || !bounded_u64(resources, "memory_max_bytes", 16_777_216, u64::MAX)
            || !bounded_u64(resources, "pids_max", 1, 65_536)
            || !bounded_u64(resources, "wall_time_seconds", 1, 86_400)
            || !bounded_u64(resources, "workspace_max_bytes", 1_048_576, u64::MAX)
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let workspace = object.get("workspace").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(workspace, &["workspace_id", "source_sha256", "output_policy_id"])
            || !valid_id(workspace.get("workspace_id").and_then(Value::as_str))
            || !valid_sha(workspace.get("source_sha256").and_then(Value::as_str))
            || !valid_id(workspace.get("output_policy_id").and_then(Value::as_str))
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let network = object.get("network").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(network, &["enabled", "egress_profile"])
            || network.get("enabled").and_then(Value::as_bool) != Some(false)
            || network.get("egress_profile").and_then(Value::as_str) != Some("none")
        { return Err(OwnerApprovalError::InvalidEnvelope); }

        let capabilities = object.get("capabilities").and_then(Value::as_array).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if capabilities.len() > 64 { return Err(OwnerApprovalError::InvalidEnvelope); }
        let mut unique_capabilities = std::collections::BTreeSet::new();
        for capability in capabilities {
            let Some(value) = capability.as_str() else { return Err(OwnerApprovalError::InvalidEnvelope); };
            if value.is_empty() || value.len() > 128 || !value.as_bytes()[0].is_ascii_lowercase()
                || !value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'.' || b == b'_' || b == b'-')
                || !unique_capabilities.insert(value)
            { return Err(OwnerApprovalError::InvalidEnvelope); }
        }

        let artifact = object.get("artifact_policy").and_then(Value::as_object).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if !exact_keys(artifact, &["max_artifact_bytes", "max_files", "allowed_relative_paths"])
            || !bounded_u64(artifact, "max_artifact_bytes", 1, u64::MAX)
            || !bounded_u64(artifact, "max_files", 1, 4096)
        { return Err(OwnerApprovalError::InvalidEnvelope); }
        let paths = artifact.get("allowed_relative_paths").and_then(Value::as_array).ok_or(OwnerApprovalError::InvalidEnvelope)?;
        if paths.len() > 256 { return Err(OwnerApprovalError::InvalidEnvelope); }
        let mut unique_paths = std::collections::BTreeSet::new();
        for path in paths {
            let Some(value) = path.as_str() else { return Err(OwnerApprovalError::InvalidEnvelope); };
            if !safe_relative_path(value) || !unique_paths.insert(value) {
                return Err(OwnerApprovalError::InvalidEnvelope);
            }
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
            nonce, signed_message, signature, claims: value,
        })
    }
}


fn exact_keys(object: &serde_json::Map<String, Value>, expected: &[&str]) -> bool {
    object.len() == expected.len() && expected.iter().all(|key| object.contains_key(*key))
}
fn valid_id(value: Option<&str>) -> bool {
    value.is_some_and(|v| !v.is_empty() && v.len() <= 64
        && v.as_bytes()[0].is_ascii_alphanumeric()
        && v.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'_' || b == b'-'))
}
fn valid_sha(value: Option<&str>) -> bool {
    value.is_some_and(|v| v.len() == 64 && v.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
}
fn bounded_u64(object: &serde_json::Map<String, Value>, key: &str, min: u64, max: u64) -> bool {
    object.get(key).and_then(Value::as_u64).is_some_and(|v| v >= min && v <= max)
}
fn safe_relative_path(value: &str) -> bool {
    !value.is_empty() && value.len() <= 512 && !value.starts_with('/')
        && value.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'_' || b == b'-' || b == b'/')
        && !value.split('/').any(|part| part.is_empty() || part == "." || part == "..")
}

fn valid_identity(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.as_bytes()[0].is_ascii_alphanumeric()
        && value.bytes().all(|byte| byte.is_ascii_alphanumeric()
            || byte == b'-' || byte == b'_' || byte == b'.')
}

fn decode_signature_base64(value: &str) -> Result<[u8; 64], OwnerApprovalError> {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    if value.len() != 88 || !value.ends_with("==") { return Err(OwnerApprovalError::InvalidEnvelope); }
    let bytes = value.as_bytes();
    let mut output = [0u8; 64];
    let mut written = 0usize;
    for chunk in bytes[..84].chunks_exact(4) {
        let mut v = [0u8; 4];
        for (index, byte) in chunk.iter().enumerate() {
            v[index] = TABLE.iter().position(|candidate| candidate == byte)
                .ok_or(OwnerApprovalError::InvalidEnvelope)? as u8;
        }
        output[written] = (v[0] << 2) | (v[1] >> 4);
        output[written + 1] = (v[1] << 4) | (v[2] >> 2);
        output[written + 2] = (v[2] << 6) | v[3];
        written += 3;
    }
    let tail = &bytes[84..86];
    let a = TABLE.iter().position(|candidate| *candidate == tail[0])
        .ok_or(OwnerApprovalError::InvalidEnvelope)? as u8;
    let b = TABLE.iter().position(|candidate| *candidate == tail[1])
        .ok_or(OwnerApprovalError::InvalidEnvelope)? as u8;
    if b & 0x0f != 0 || written != 63 { return Err(OwnerApprovalError::InvalidEnvelope); }
    output[written] = (a << 2) | (b >> 4);
    Ok(output)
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
        bindings: &BuildExecutionBindings,
    ) -> Result<(), OwnerApprovalError>
    where
        S: OwnerApprovalSignatureVerifier,
        C: OwnerApprovalClock,
        N: OwnerApprovalNonceLedger,
    {
        if !bindings.matches(&admission.claims) {
            return Err(OwnerApprovalError::WrongOperation);
        }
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

    fn encode_signature(signature: &[u8; 64]) -> String {
        const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        let mut out = String::with_capacity(88);
        for chunk in signature.chunks_exact(3) {
            let a = chunk[0]; let b = chunk[1]; let d = chunk[2];
            out.push(TABLE[(a >> 2) as usize] as char);
            out.push(TABLE[(((a & 3) << 4) | (b >> 4)) as usize] as char);
            out.push(TABLE[(((b & 15) << 2) | (d >> 6)) as usize] as char);
            out.push(TABLE[(d & 63) as usize] as char);
        }
        let last = signature[63];
        out.push(TABLE[(last >> 2) as usize] as char);
        out.push(TABLE[((last & 3) << 4) as usize] as char);
        out.push('=');
        out.push('=');
        out
    }

    fn test_bindings() -> BuildExecutionBindings {
        BuildExecutionBindings {
            request_sha256: "a".repeat(64), policy_revision: "guardian-policy-v1".into(),
            runtime_binary_sha256: "b".repeat(64), runtime_protocol_version: 1,
            isolation_profile_id: "linux-ns-v1".into(), runtime_evidence_sha256: "c".repeat(64),
            toolchain_name: "rust".into(), toolchain_version: "1.77".into(),
            target_triple: "x86_64-unknown-linux-gnu".into(),
            executable_sha256: "d".repeat(64), sysroot_sha256: "e".repeat(64),
            archive_sha256: "f".repeat(64), cpu_quota_micros: 100000,
            memory_max_bytes: 268435456, pids_max: 32, wall_time_seconds: 600,
            workspace_max_bytes: 10485760, workspace_id: "ws-001".into(),
            source_sha256: "1".repeat(64), output_policy_id: "artifact-v1".into(),
            network_enabled: false, egress_profile: "none".into(),
            capabilities: vec!["component.build".into()], max_artifact_bytes: 10485760,
            max_files: 128, allowed_relative_paths: vec!["target/release/component".into()],
        }
    }

    fn root_pin() -> PlatformOwnerRootKey {
        let public_key = [7u8; 32];
        let digest_hex = crate::artifact_verifier::kernel_sha256_bytes(&public_key).unwrap();
        let mut digest = [0u8; 32];
        for (index, byte) in digest.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&digest_hex[index * 2..index * 2 + 2], 16).unwrap();
        }
        PlatformOwnerRootKey::test_only_from_parts("owner-root-01".into(), public_key, digest).unwrap()
    }

    fn admission() -> BuildExecutionAdmission {
        let mut value = serde_json::json!({
            "schema_version": 1, "decision": "admit", "admission_id": "adm-001",
            "request_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "policy_revision": "guardian-policy-v1",
            "authority": {"authority_id": "guardian", "key_id": "owner-root-01", "algorithm": "Ed25519"},
            "issued_at": 1000, "expires_at": 1100,
            "nonce": "0303030303030303030303030303030303030303030303030303030303030303",
            "runtime": {"binary_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","protocol_version":1,"isolation_profile_id":"linux-ns-v1","evidence_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
            "toolchain": {"name":"rust","version":"1.77","target_triple":"x86_64-unknown-linux-gnu","executable_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","sysroot_sha256":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","archive_sha256":"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"},
            "resources": {"cpu_quota_micros":100000,"memory_max_bytes":268435456,"pids_max":32,"wall_time_seconds":600,"workspace_max_bytes":10485760},
            "workspace": {"workspace_id":"ws-001","source_sha256":"1111111111111111111111111111111111111111111111111111111111111111","output_policy_id":"artifact-v1"},
            "network": {"enabled":false,"egress_profile":"none"},
            "capabilities": ["component.build"],
            "artifact_policy": {"max_artifact_bytes":10485760,"max_files":128,"allowed_relative_paths":["target/release/component"]}
        });
        value.as_object_mut().unwrap().insert(
            "signature_base64".into(),
            Value::String(encode_signature(&[9u8; 64])),
        );
        BuildExecutionAdmission::from_canonical_envelope(&serde_json::to_vec(&value).unwrap()).unwrap()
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
    fn rejects_each_live_binding_group_before_signature_or_nonce() {
        let mutations: Vec<Box<dyn Fn(&mut BuildExecutionBindings)>> = vec![
            Box::new(|v| v.request_sha256.push('0')),
            Box::new(|v| v.policy_revision.push_str("-changed")),
            Box::new(|v| v.runtime_binary_sha256.push('0')),
            Box::new(|v| v.runtime_protocol_version += 1),
            Box::new(|v| v.isolation_profile_id.push_str("-changed")),
            Box::new(|v| v.runtime_evidence_sha256.push('0')),
            Box::new(|v| v.toolchain_name.push_str("-changed")),
            Box::new(|v| v.toolchain_version.push_str("-changed")),
            Box::new(|v| v.target_triple.push_str("-changed")),
            Box::new(|v| v.executable_sha256.push('0')),
            Box::new(|v| v.sysroot_sha256.push('0')),
            Box::new(|v| v.archive_sha256.push('0')),
            Box::new(|v| v.cpu_quota_micros += 1),
            Box::new(|v| v.memory_max_bytes += 1),
            Box::new(|v| v.pids_max += 1),
            Box::new(|v| v.wall_time_seconds += 1),
            Box::new(|v| v.workspace_max_bytes += 1),
            Box::new(|v| v.workspace_id.push_str("-changed")),
            Box::new(|v| v.source_sha256.push('0')),
            Box::new(|v| v.output_policy_id.push_str("-changed")),
            Box::new(|v| v.network_enabled = true),
            Box::new(|v| v.egress_profile.push_str("-changed")),
            Box::new(|v| v.capabilities.push("unlisted".into())),
            Box::new(|v| v.max_artifact_bytes += 1),
            Box::new(|v| v.max_files += 1),
            Box::new(|v| v.allowed_relative_paths.push("unexpected".into())),
        ];
        for mutate in mutations {
            let signature_calls = Arc::new(AtomicUsize::new(0));
            let ledger_calls = Arc::new(AtomicUsize::new(0));
            let mut live = test_bindings();
            mutate(&mut live);
            let mut verifier = verifier(true, 1050, false, signature_calls.clone(), ledger_calls.clone());
            assert_eq!(verifier.verify_and_consume(&admission(), &live), Err(OwnerApprovalError::WrongOperation));
            assert_eq!(signature_calls.load(Ordering::SeqCst), 0);
            assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
        }
    }

    #[test]
    fn verifies_signature_time_and_consumes_nonce_once() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission(), &test_bindings()), Ok(()));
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
        assert_eq!(verifier.verify_and_consume(&value, &test_bindings()), Err(OwnerApprovalError::WrongOperation));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 0);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_invalid_signature_before_nonce() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(false, 1050, false, signature_calls.clone(), ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission(), &test_bindings()), Err(OwnerApprovalError::InvalidSignature));
        assert_eq!(signature_calls.load(Ordering::SeqCst), 1);
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_future_and_expired_admissions_before_nonce() {
        for now in [999, 1100] {
            let signature_calls = Arc::new(AtomicUsize::new(0));
            let ledger_calls = Arc::new(AtomicUsize::new(0));
            let mut verifier = verifier(true, now, false, signature_calls, ledger_calls.clone());
            assert_eq!(verifier.verify_and_consume(&admission(), &test_bindings()), Err(OwnerApprovalError::Expired));
            assert_eq!(ledger_calls.load(Ordering::SeqCst), 0);
        }
    }

    #[test]
    fn propagates_nonce_replay_denial() {
        let signature_calls = Arc::new(AtomicUsize::new(0));
        let ledger_calls = Arc::new(AtomicUsize::new(0));
        let mut verifier = verifier(true, 1050, true, signature_calls, ledger_calls.clone());
        assert_eq!(verifier.verify_and_consume(&admission(), &test_bindings()), Err(OwnerApprovalError::Replay));
        assert_eq!(ledger_calls.load(Ordering::SeqCst), 1);
    }


    #[test]
    fn parser_rejects_unknown_nested_fields_and_enabled_network() {
        let mut value: Value = serde_json::from_slice(
            admission().signed_message.strip_prefix(BUILD_ADMISSION_DOMAIN).unwrap(),
        ).unwrap();
        value["runtime"]["unreviewed"] = Value::Bool(true);
        value["signature_base64"] = Value::String(encode_signature(&[9u8; 64]));
        assert!(BuildExecutionAdmission::from_canonical_envelope(&serde_json::to_vec(&value).unwrap()).is_err());

        let mut value: Value = serde_json::from_slice(
            admission().signed_message.strip_prefix(BUILD_ADMISSION_DOMAIN).unwrap(),
        ).unwrap();
        value["network"]["enabled"] = Value::Bool(true);
        value["signature_base64"] = Value::String(encode_signature(&[9u8; 64]));
        assert!(BuildExecutionAdmission::from_canonical_envelope(&serde_json::to_vec(&value).unwrap()).is_err());
    }

    #[test]
    fn signature_base64_is_canonical_and_decodes_exactly() {
        let parsed = admission();
        assert_eq!(parsed.signature, [9u8; 64]);
        let mut malformed = encode_signature(&[9u8; 64]);
        malformed.replace_range(86..88, "A=");
        assert!(decode_signature_base64(&malformed).is_err());
        assert!(decode_signature_base64("!".repeat(88).as_str()).is_err());
        assert!(decode_signature_base64("A".repeat(88).as_str()).is_err());
    }

    #[test]
    fn parser_rejects_duplicate_and_noncanonical_json() {
        let duplicate = br#"{"schema_version":1,"schema_version":1}"#.to_vec();
        assert!(BuildExecutionAdmission::from_canonical_envelope(&duplicate).is_err());

        let trailing_space = b"{\"schema_version\":1} ".to_vec();
        assert!(BuildExecutionAdmission::from_canonical_envelope(&trailing_space).is_err());
    }}
