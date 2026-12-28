from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "alpha-layer/isolation-runtime/src/signature.rs"
HASHING = ROOT / "alpha-layer/isolation-runtime/src/artifact_verifier.rs"
AUTHORITY = ROOT / "alpha-layer/isolation-runtime/src/runtime_trust.rs"
LIB = ROOT / "alpha-layer/isolation-runtime/src/lib.rs"
README = ROOT / "alpha-layer/isolation-runtime/README.md"

source = SOURCE.read_text(encoding="utf-8")
hashing = HASHING.read_text(encoding="utf-8")
authority = AUTHORITY.read_text(encoding="utf-8")
lib = LIB.read_text(encoding="utf-8")
readme = README.read_text(encoding="utf-8")

required_source = (
    "pub struct TrustAnchorState",
    "pub unsafe trait MonotonicTrustAnchor",
    "fn read_state(&mut self) -> Result<TrustAnchorState, TrustAnchorError>;",
    "fn compare_and_advance(",
    "state_sha256: String",
    "PersistentTrustStoreError::AnchorMismatch",
    "PersistentTrustStoreError::AnchorDigestMismatch",
    "PersistentTrustStoreError::AnchorUnavailable",
    "self.anchor.compare_and_advance(&anchored, next_anchor)",
    "persistent_trust_store_detects_rollback_against_anchor",
    "persistent_trust_store_detects_same_sequence_state_tampering",
)
for marker in required_source:
    assert marker in source, f"missing monotonic trust invariant: {marker}"

assert "pub(crate) fn kernel_sha256_bytes" in hashing
assert "bytes.chunks(READ_CHUNK_BYTES)" in hashing
assert "value.bytes.len() > MAX_VALUE_BYTES" in source
assert "bytes.len() > MAX_VALUE_BYTES" in source
assert "AF_ALG" in hashing and "sha256" in hashing
assert "pub(crate) struct RuntimeTrustAuthority" in authority
assert "pub(crate) fn provision_publisher" in authority
assert "pub(crate) fn revoke_publisher" in authority
assert "pub(crate) fn verify_component" in authority
assert "pub(crate) trait PlatformOwnerApprovalVerifier" in authority
assert "pub(crate) unsafe trait OwnerApprovalSignatureVerifier" in authority
assert "pub(crate) struct PlatformOwnerRootKey" in authority
assert "from_platform_image(" in authority
assert "OWNER_ROOT_MANIFEST_MAGIC" in authority
assert "OWNER_ROOT_MANIFEST_DOMAIN" in authority
assert "pub(crate) unsafe trait InstallationManifestVerifier" in authority
assert "pub(crate) struct PlatformOwnerRootBootstrap" in authority
assert "authenticate_manifest" in authority
assert "bootstrap_authenticates_manifest_before_constructing_owner_pin" in authority
assert "bootstrap_rejects_tampered_manifest_signature_and_trailing_data" in authority
assert "bootstrap_rejects_wrong_magic_version_and_oversized_manifest" in authority
assert "bootstrap_rejects_signature_not_bound_to_manifest" in authority
assert "input.len() > 256" in authority
assert "input.len() < FIXED" in authority
assert "cursor != input.len()" in authority
assert "OWNER_ROOT_MANIFEST_VERSION" in authority
assert "No son una implementación criptográfica" in readme
assert "image_pinned_sha256" in authority
assert "self.signature.verify(&self.pinned_root, &message, approval.signature())?" in authority
assert "assert_eq!(pinned_root.public_key(), &[7u8; 32])" in authority
assert "platform_root_pin_rejects_malformed_identity_and_wrong_image_digest" in authority
assert "pub(crate) trait OwnerApprovalClock" in authority
assert "pub(crate) unsafe trait OwnerApprovalNonceLedger" in authority
assert "pub(crate) struct VerifiedOwnerApprovalVerifier" in authority
assert "OWNER_APPROVAL_DOMAIN" in authority
assert "composite_verifier_rejects_bad_signature_before_clock_or_nonce_access" in authority
assert "self.clock.unix_time_seconds()?" in authority
assert "self.nonce_ledger.consume_once(self.pinned_root.key_id(), approval.nonce())" in authority
assert "composite_verifier_rejects_expired_approval_before_nonce_consumption" in authority
assert "platform_root_pin_rejects_malformed_identity_and_wrong_image_digest" in authority
assert "zero_trusted_time_fails_closed_without_consuming_nonce" in authority
assert "nonce_ledger_replay_result_is_propagated_without_retry" in authority
assert "composite_verifier_checks_domain_and_accepts_unexpired_approval" in authority
assert "verify_and_consume" in authority
assert "TrustAdminOperation::ProvisionPublisher" in authority
assert "public_key_sha256" in authority
assert "TrustAdminOperation::RevokePublisher" in authority
assert "MAX_OWNER_APPROVAL_BYTES: usize = 4096" in authority
assert 'OWNER_APPROVAL_MAGIC: &[u8; 8] = b"ALPHAOWN"' in authority
assert "OWNER_APPROVAL_VERSION: u16 = 1" in authority
assert "struct OwnerApprovalEnvelope" in authority
assert "fn parse(" in authority
assert "OWNER_NONCE_BYTES: usize = 32" in authority
assert "OWNER_SIGNATURE_BYTES: usize = 64" in authority
assert "cursor != input.len()" in authority
assert "WrongOperation" in authority
assert "canonical_revoke_envelope_parses_and_preserves_exact_signed_prefix" in authority
assert "parser_rejects_trailing_bytes_wrong_operation_and_zero_nonce" in authority
assert "signed prefix" in readme
assert "No production verifier exists" in readme
assert "rollback resistance" in authority
assert "PlatformOwnerApprovalVerifier" in readme
assert "no concrete verifier" in readme.lower()
assert "mod runtime_trust;" in lib

advance = source.index("self.anchor.compare_and_advance(&anchored, next_anchor)")
commit = source.index("transaction.commit().map_err(persistent_storage_error)?;", advance)
assert advance < commit, "ordinary storage must never commit before protected anchor advances"
assert "kernel_sha256_bytes(&bytes)" in source
assert "AnchorDigestMismatch" in source
assert "this is not security evidence" in " ".join(readme.lower().split())
assert "No hardware-backed" in readme
print("publisher trust anchor static checks passed")


TOOL = ROOT / "tools/owner_root_manifest.py"
TOOL_TESTS = ROOT / "ci/test-owner-root-manifest-tool.py"
tool = TOOL.read_text(encoding="utf-8")
tool_tests = TOOL_TESTS.read_text(encoding="utf-8")
for marker in (
    'MAGIC = b"ALPHAROT"',
    'DOMAIN = b"JAZBELX-ALPHA-OWNER-ROOT-MANIFEST-V1\\0"',
    "def build_prefix(",
    "def parse_manifest(",
    "def command_prepare(",
    "def command_assemble(",
    "signature must be exactly 64 raw bytes",
    "signature=present (not cryptographically verified by this tool)",
):
    assert marker in tool, f"missing offline manifest-tool invariant: {marker}"
assert "test_round_trip_canonical_manifest" in tool_tests
assert "test_rejects_invalid_key_identity" in tool_tests
assert "test_rejects_wrong_magic_version_truncation_and_trailing_data" in tool_tests
assert "test_rejects_wrong_signature_length_during_assembly" in tool_tests


WORKFLOW = ROOT / ".github/workflows/build-iso.yml"
IMAGE_GUARD = ROOT / "ci/guard-owner-root-image.py"
IMAGE_GUARD_TESTS = ROOT / "ci/test-owner-root-image-guard.py"
workflow = WORKFLOW.read_text(encoding="utf-8")
image_guard = IMAGE_GUARD.read_text(encoding="utf-8")
image_guard_tests = IMAGE_GUARD_TESTS.read_text(encoding="utf-8")
assert "Enforce owner-root trust material gate" in workflow
assert "python3 ci/guard-owner-root-image.py" in workflow
assert "python3 ci/test-owner-root-image-guard.py" in workflow
assert "python3 ci/test-owner-root-manifest-tool.py" in workflow
assert "unverified owner-root manifest" in image_guard
assert "installation private-key material" in image_guard
assert "owner administration stays disabled" in image_guard
assert "test_rejects_manifest_until_boot_verifier_is_integrated" in image_guard_tests
assert "test_rejects_installation_private_key_material" in image_guard_tests
