from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "alpha-layer/isolation-runtime/src/signature.rs"
README = ROOT / "alpha-layer/isolation-runtime/README.md"

source = SOURCE.read_text(encoding="utf-8")
readme = README.read_text(encoding="utf-8")

required_source = (
    "pub trait MonotonicTrustAnchor",
    "fn read_sequence(&mut self) -> Result<u64, ()>;",
    "fn compare_and_advance(&mut self, expected: u64, next: u64) -> Result<bool, ()>;",
    "anchor_sequence: u64",
    "PersistentTrustStoreError::AnchorMismatch",
    "PersistentTrustStoreError::AnchorUnavailable",
    "self.anchor.compare_and_advance(stored_sequence, next_sequence)",
    "transaction.commit().map_err(persistent_storage_error)?;",
    "persistent_trust_store_detects_rollback_against_anchor",
)
for marker in required_source:
    assert marker in source, f"missing monotonic trust invariant: {marker}"

advance = source.index("self.anchor.compare_and_advance(stored_sequence, next_sequence)")
commit = source.index("transaction.commit().map_err(persistent_storage_error)?;", advance)
assert advance < commit, "ordinary storage must never commit before the protected anchor advances"

assert "No software fallback" in source
assert "not security evidence" in readme
assert "not secure" in source
print("publisher trust monotonic-anchor static checks passed")
