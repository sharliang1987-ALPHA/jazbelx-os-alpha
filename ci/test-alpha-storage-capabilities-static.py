"""Static guardrails for component-scoped native storage capabilities."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "alpha-layer/component-sdk/storage"


def test_capability_types_are_exported():
    source = (STORAGE / "src/lib.rs").read_text()
    assert "pub mod capability;" in source
    assert "AuthorizedStorageBackend" in source
    assert "StorageGrantRegistry" in source


def test_grants_bind_component_to_exact_namespace_and_operations():
    source = (STORAGE / "src/capability.rs").read_text()
    for token in (
        "component_id: String",
        "namespace: StorageNamespace",
        "read: bool",
        "scan: bool",
        "put: bool",
        "delete: bool",
        "NamespaceMismatch",
        "DuplicateGrant",
        "UnknownComponent",
    ):
        assert token in source


def test_scoped_backend_checks_every_backend_operation():
    source = (STORAGE / "src/capability.rs").read_text()
    for token in (
        "fn current_generation",
        "fn read_at",
        "fn scan_at",
        "fn commit",
        "self.check(StorageOperation::Read)",
        "self.check(StorageOperation::Scan)",
        "self.check(StorageOperation::Put)",
        "self.check(StorageOperation::Delete)",
        "self.check_namespace(namespace)",
    ):
        assert token in source


def test_component_cannot_write_reserved_schema_metadata():
    source = (STORAGE / "src/capability.rs").read_text()
    assert 'b"__alpha/schema_version"' in source
    assert "component_cannot_modify_reserved_schema_version" in source


def test_registry_revocation_and_fail_closed_cases_are_covered():
    source = (STORAGE / "src/capability.rs").read_text()
    for token in (
        "pub fn revoke",
        "rejects_unknown_component_and_wrong_namespace",
        "read_only_grant_cannot_write_or_delete",
        "write_only_grant_cannot_read",
        "revoke_prevents_new_capability_issuance",
    ):
        assert token in source


def test_storage_readme_discloses_runtime_boundary_and_revocation_semantics():
    readme = (STORAGE / "README.md").read_text()
    assert "authenticated component ID" in readme
    assert "no wildcard namespaces" in readme
    assert "already issued" in readme
    assert "not been compiled or executed" in readme

def test_registry_supports_multiple_exact_namespaces_per_component():
    source = (STORAGE / "src/capability.rs").read_text()
    assert "BTreeMap<(String, StorageNamespace), StorageGrant>" in source
    assert "component_ids_support_reverse_domain_notation_and_multiple_namespaces" in source
    assert "grants.retain(|(id, _), _| id != component_id)" in source
    assert "Arc<RwLock<BTreeMap" in source
    assert "revocation_is_shared_with_cloned_runtime_registry_handles" in source
