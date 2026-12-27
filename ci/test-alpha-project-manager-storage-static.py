"""Static guardrails for the Project Manager native storage adapter."""
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "alpha-layer/components/org-jazbelx-project-manager"
STORAGE = ROOT / "alpha-layer/component-sdk/storage"


def test_project_manager_uses_only_the_local_storage_contract():
    cargo = tomllib.loads((PROJECT / "Cargo.toml").read_text())
    assert cargo["dependencies"] == {
        "alpha-storage-contract": {"path": "../../component-sdk/storage"}
    }
    lock = tomllib.loads((PROJECT / "Cargo.lock").read_text())
    names = {item["name"] for item in lock["package"]}
    assert names == {"alpha_project_manager", "alpha-storage-contract"}


def test_persistent_adapter_uses_namespaced_storage_transactions():
    source = (PROJECT / "src/storage.rs").read_text()
    for token in (
        "JournalStorageBackend",
        "MigrationEngine::migrate",
        "ProjectManagerSchemaV1",
        "fn from_version(&self) -> u32",
        "fn to_version(&self) -> u32",
        "StorageTransaction::begin",
        "NEXT_ID_KEY",
        "PROJECT_PREFIX",
        "tx.commit()",
        "fn initialize_next_id",
        "fn decode_project",
        "fn map_storage_error",
    ):
        assert token in source


def test_project_id_and_record_are_committed_together():
    source = (PROJECT / "src/storage.rs").read_text()
    insert = source.split("fn insert(&mut self, project: Project)", 1)[1].split(
        "fn get(&self", 1
    )[0]
    assert "tx.put(project_key(project.id)" in insert
    assert "tx.put(NEXT_ID_KEY.to_vec()" in insert
    assert "tx.commit()" in insert


def test_project_manager_does_not_open_files_directly():
    source = (PROJECT / "src/storage.rs").read_text()
    forbidden = ("std::fs", "OpenOptions", "File::open", "TcpStream", "Command::new")
    assert not any(token in source for token in forbidden)


def test_persistent_adapter_documents_unfinished_operational_limits():
    readme = (PROJECT / "README.md").read_text()
    assert "single-process/single-writer" in readme
    assert "not been compiled or executed" in readme
    assert "Runtime supplies and protects the storage root" in readme
    assert "schema v1 validation" in readme
