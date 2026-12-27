"""Static guardrails for the native ABI storage host adapter."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "alpha-layer/component-sdk/storage"


def test_storage_depends_only_on_local_component_abi():
    cargo = (STORAGE / "Cargo.toml").read_text()
    assert 'alpha-component-abi = { path = "../abi" }' in cargo
    lock = (STORAGE / "Cargo.lock").read_text()
    assert 'name = "alpha-component-abi"' in lock
    assert '"alpha-component-abi"' in lock


def test_host_api_binds_identity_and_namespace_outside_request_payload():
    source = (STORAGE / "src/host_api.rs").read_text()
    assert "authenticated_component_id" in source
    assert "component_id: String" in source
    assert "StorageNamespace::new(namespace_text.to_owned())" in source
    assert "authorize(&context.component_id, &namespace" in source
    assert "authenticated_component_id" in source
    assert "payload.component_id" not in source


def test_host_api_exposes_only_explicit_storage_opcodes():
    source = (STORAGE / "src/host_api.rs").read_text()
    for token in (
        "STORAGE_OPCODE_READ",
        "STORAGE_OPCODE_SCAN",
        "STORAGE_OPCODE_PUT",
        "STORAGE_OPCODE_DELETE",
        "MAX_MESSAGE_BYTES",
        "MAX_RESPONSE_BYTES",
        "StorageTransaction::begin",
    ):
        assert token in source


def test_host_api_returns_abi_status_and_contains_panics():
    source = (STORAGE / "src/host_api.rs").read_text()
    assert "catch_unwind(AssertUnwindSafe" in source
    assert "ComponentStatusV1::PermissionDenied" in source
    assert "ComponentStatusV1::Unsupported" in source
    assert "ComponentStatusV1::InvalidArgument" in source


def test_host_owned_buffers_are_tracked_before_release():
    source = (STORAGE / "src/host_api.rs").read_text()
    assert "outstanding_buffers: Mutex<HostBufferRegistry>" in source
    assert "MAX_LIFETIME_BUFFER_BYTES" in source
    assert "registry.allocations.insert(pointer as usize, HostBufferAllocation" in source
    assert "allocation.capacity != buffer.capacity || allocation.released" in source
    assert "allocator address reuse (ABA)" in source


def test_storage_host_is_exported_from_contract_crate():
    source = (STORAGE / "src/lib.rs").read_text()
    assert "pub mod host_api;" in source
    assert "pub use host_api::{StorageHost" in source


def test_documentation_discloses_runtime_wiring_and_pointer_limits():
    readme = (STORAGE / "README.md").read_text()
    assert "No existing loader currently constructs" in readme
    assert "Foreign pointers still require a fault-contained ABI boundary" in readme
    assert "has not been compiled or executed" in readme

def test_host_dispatch_tests_cover_grants_and_malformed_requests():
    source = (STORAGE / "src/host_api.rs").read_text()
    for token in (
        "host_dispatch_puts_and_reads_only_from_granted_namespace",
        "host_dispatch_allows_second_explicit_namespace_but_not_an_ungranted_one",
        "host_dispatch_rejects_invalid_namespace_and_malformed_put",
        "host_dispatch_observes_shared_grant_revocation",
        "host_dispatch_rejects_unknown_opcodes",
    ):
        assert token in source
