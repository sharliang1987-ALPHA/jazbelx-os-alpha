"""Static guardrails for the dependency-free ALPHA storage contract."""
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "alpha-layer/component-sdk/storage"


def test_storage_crate_is_dependency_free_and_locked():
    cargo = tomllib.loads((CRATE / "Cargo.toml").read_text())
    lock = tomllib.loads((CRATE / "Cargo.lock").read_text())
    assert cargo["dependencies"] == {}
    assert lock["version"] == 4
    assert lock["package"] == [{"name": "alpha-storage-contract", "version": "0.1.0"}]


def test_storage_contract_has_transaction_and_generation_guards():
    source = (CRATE / "src/lib.rs").read_text()
    for token in (
        "pub trait StorageBackend",
        "pub struct StorageTransaction",
        "fn read_at",
        "fn scan_at",
        "fn commit",
        "expected_generation",
        "MAX_MUTATIONS_PER_TRANSACTION",
        "PermissionDenied",
    ):
        assert token in source


def test_storage_contract_does_not_implement_direct_filesystem_access():
    source = (CRATE / "src/lib.rs").read_text()
    forbidden = ("std::fs", "OpenOptions", "File::open", "TcpStream", "Command::new")
    assert not any(token in source for token in forbidden)


def test_runtime_durability_obligations_are_documented():
    readme = (CRATE / "README.md").read_text()
    assert "durable persistence" in readme
    assert "recover and validate its journal" in readme
    assert "not by opening files" in readme


def test_journal_backend_is_runtime_owned_and_durable():
    contract = (CRATE / "src/lib.rs").read_text()
    journal = (CRATE / "src/journal.rs").read_text()
    assert "pub use journal::JournalStorageBackend" in contract
    assert "create_new(true)" in journal
    assert "sync_all()" in journal
    assert "fn replay(" in journal
    assert "file.set_len(offset as u64)" in journal
    assert "crc32(payload) != stored_crc" in journal


def test_journal_backend_documents_single_writer_and_integrity_limits():
    readme = (CRATE / "README.md").read_text()
    assert "single-writer, single-process" in readme
    assert "not a security boundary" in readme
    assert "not deleted" in readme
