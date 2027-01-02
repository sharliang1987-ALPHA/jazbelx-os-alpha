import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "alpha-layer/build-engine/execution-admission-v1.schema.json"
CONTRACT_PATH = ROOT / "alpha-layer/build-engine/EXECUTION-ADMISSION-CONTRACT.md"
schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema)
sha = "a" * 64
valid = {
    "schema_version": 1, "decision": "admit", "admission_id": "adm-001",
    "request_sha256": sha, "policy_revision": "guardian-policy-v1",
    "authority": {"authority_id": "guardian", "key_id": "owner-root-01", "algorithm": "Ed25519"},
    "issued_at": 1000, "expires_at": 1100, "nonce": "b" * 64,
    "runtime": {"binary_sha256": sha, "protocol_version": 1, "isolation_profile_id": "linux-build-v1", "evidence_sha256": sha},
    "toolchain": {"name": "rust", "version": "stable-1", "target_triple": "x86_64-unknown-linux-gnu", "executable_sha256": sha, "sysroot_sha256": sha, "archive_sha256": sha},
    "resources": {"cpu_quota_micros": 100000, "memory_max_bytes": 1073741824, "pids_max": 64, "wall_time_seconds": 600, "workspace_max_bytes": 1073741824},
    "workspace": {"workspace_id": "ws-001", "source_sha256": sha, "output_policy_id": "rlib-only-v1"},
    "network": {"enabled": False, "egress_profile": "none"},
    "capabilities": ["build.compile"],
    "artifact_policy": {"max_artifact_bytes": 268435456, "max_files": 16, "allowed_relative_paths": ["out/component.rlib"]},
    "signature_base64": "A" * 86 + "=="
}
assert not list(validator.iter_errors(valid)), "valid admission fixture rejected"

for mutate in (
    lambda item: item["network"].update(enabled=True),
    lambda item: item["runtime"].update(protocol_version=2),
    lambda item: item.update(unexpected=True),
    lambda item: item.update(request_sha256="not-a-digest"),
    lambda item: item["artifact_policy"].update(allowed_relative_paths=["../escape"]),
    lambda item: item.update(signature_base64="short"),
):
    candidate = json.loads(json.dumps(valid))
    mutate(candidate)
    assert list(validator.iter_errors(candidate)), "invalid admission fixture accepted"

assert "execution_permitted" in CONTRACT_PATH.read_text(encoding="utf-8")
assert "never an authorization token" in CONTRACT_PATH.read_text(encoding="utf-8")
print("execution-admission v1 schema and fail-closed structural cases passed")
