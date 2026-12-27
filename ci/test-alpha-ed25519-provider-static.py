from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "alpha-layer/isolation-runtime"
CARGO = (CRATE / "Cargo.toml").read_text(encoding="utf-8")
TRUST = (CRATE / "src/runtime_trust.rs").read_text(encoding="utf-8")
CRYPTO_PATH = CRATE / "src/runtime_trust/crypto.rs"
CRYPTO = CRYPTO_PATH.read_text(encoding="utf-8")
README = (CRATE / "README.md").read_text(encoding="utf-8")
PUBLIC_KEY_INPUT = CRATE / "config/owner-root/installation-root.pub"

assert 'default = []' in CARGO
assert 'owner-root-production = ["dep:ed25519-dalek"]' in CARGO
assert 'version = "=2.1.1"' in CARGO
assert 'default-features = false' in CARGO
assert 'features = ["std"]' in CARGO
assert '#[cfg(feature = "owner-root-production")]' in TRUST
assert 'pub(crate) use crypto::EmbeddedInstallationRootVerifier' in TRUST
assert 'include_bytes!("../../config/owner-root/installation-root.pub")' in CRYPTO
assert 'VerifyingKey::from_bytes(public_key)' in CRYPTO
assert 'key.verify_strict(message, &signature)' in CRYPTO
assert 'impl InstallationManifestVerifier for EmbeddedInstallationRootVerifier' in CRYPTO
assert 'impl OwnerApprovalSignatureVerifier for EmbeddedInstallationRootVerifier' in CRYPTO
assert 'pinned_root.public_key()' in CRYPTO
assert 'verifies_rfc8032_ed25519_known_answer' in CRYPTO
assert 'rejects_modified_message_and_signature' in CRYPTO
assert not PUBLIC_KEY_INPUT.exists(), "Do not commit an installation root key in source"
assert "owner-root-production" in README
assert "no key has been generated or invented" in README
assert "ISO workflow remains candidate-only" in README
print("feature-gated Ed25519 provider static checks passed")
