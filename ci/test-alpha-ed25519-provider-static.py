from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "alpha-layer/isolation-runtime"
CARGO_PATH = CRATE / "Cargo.toml"
LOCK_PATH = CRATE / "Cargo.lock"
CARGO_TEXT = CARGO_PATH.read_text(encoding="utf-8")
LOCK_TEXT = LOCK_PATH.read_text(encoding="utf-8")
CARGO = tomllib.loads(CARGO_TEXT)
LOCK = tomllib.loads(LOCK_TEXT)
TRUST = (CRATE / "src/runtime_trust.rs").read_text(encoding="utf-8")
CRYPTO = (CRATE / "src/runtime_trust/crypto.rs").read_text(encoding="utf-8")
README = (CRATE / "README.md").read_text(encoding="utf-8")
PUBLIC_KEY_INPUT = CRATE / "config/owner-root/installation-root.pub"

# Until a real key is provisioned, production crypto must not enter the
# default build graph or force a Cargo.lock rewrite under --locked.
assert CARGO.get("features", {}).get("default") == []
assert "owner-root-production" not in CARGO.get("features", {})
assert "ed25519-dalek" not in CARGO.get("dependencies", {})
crate_lock = next(p for p in LOCK["package"] if p["name"] == "alpha-isolation-runtime")
assert "ed25519-dalek" not in crate_lock.get("dependencies", [])
assert "owner-root-production" not in TRUST
assert "mod crypto;" not in TRUST
assert "pub(crate) fn from_platform_image(" not in TRUST
assert "fn from_platform_image(" in TRUST
assert "#[cfg(test)]\npub(crate) unsafe trait InstallationManifestVerifier" in TRUST
assert "#[cfg(test)]\npub(crate) struct PlatformOwnerRootBootstrap" in TRUST
assert "#[cfg(test)]\nimpl<V: InstallationManifestVerifier> PlatformOwnerRootBootstrap<V>" in TRUST
assert "#[cfg(test)]\n    pub(crate) fn test_only_from_parts(" in TRUST
BUILD_ADMISSION = (CRATE / "src/runtime_trust/build_admission.rs").read_text(encoding="utf-8")
assert "PlatformOwnerRootKey::from_platform_image(" not in BUILD_ADMISSION
assert "runtime_trust/crypto.rs" in TRUST
assert not PUBLIC_KEY_INPUT.exists(), "Do not commit an installation root key in source"

# Preserve the staged implementation's intended contract for later, explicit
# activation after key provisioning and lockfile regeneration.
assert 'VerifyingKey::from_bytes(public_key)' in CRYPTO
assert 'key.verify_strict(message, &signature)' in CRYPTO
assert 'unsafe impl InstallationManifestVerifier for EmbeddedInstallationRootVerifier' in CRYPTO
assert 'unsafe impl OwnerApprovalSignatureVerifier for EmbeddedInstallationRootVerifier' in CRYPTO
assert 'pinned_root.public_key()' in CRYPTO
assert 'verifies_rfc8032_ed25519_known_answer' in CRYPTO
assert 'rejects_modified_message_and_signature' in CRYPTO
assert "not linked into the crate yet" in README
assert "regenerate Cargo.lock with Cargo" in README
assert "candidate-only" in README

# The repository's Rust validation must keep the lockfile strict.
validation = (ROOT / ".github/workflows/validate-alpha.yml").read_text(encoding="utf-8")
assert "cargo test --manifest-path alpha-layer/isolation-runtime/Cargo.toml --locked" in validation
print("owner-root crypto staging and Cargo.lock consistency checks passed")
