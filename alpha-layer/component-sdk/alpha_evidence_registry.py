"""Append-only metadata registry for validated ALPHA test-design evidence.

This registry records design-time provenance only. It cannot accept execution
claims, test outcomes, coverage claims, approvals, or Guardian authorizations.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any


MAX_REGISTRY_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 100_000
_DIGEST = re.compile(r"[0-9a-f]{64}")
_RECORD_KEYS = {
    "evidence_id",
    "evidence_type",
    "component_id",
    "component_version",
    "component_source_sha256",
    "generation_manifest_sha256",
    "acceptance_plan_sha256",
    "validated_design_sha256",
    "case_ids",
    "criterion_ids",
    "assertion_count",
    "design_status",
    "execution_status",
    "test_execution_performed",
    "runtime_behavior_verified",
    "coverage_established",
    "approval_status",
}


class EvidenceRegistryError(ValueError):
    """Evidence metadata is invalid, conflicting, or unsafe to persist."""


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise EvidenceRegistryError("Evidence data is not canonical JSON.") from exc


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _require_digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise EvidenceRegistryError(f"{label} must be a lowercase SHA-256 digest.")
    return value


def _verify_self_digest(document: dict[str, Any], field: str, label: str) -> str:
    supplied = _require_digest(document.get(field), label)
    payload = dict(document)
    payload.pop(field, None)
    if _sha256(payload) != supplied:
        raise EvidenceRegistryError(f"{label} does not match document content.")
    return supplied


def create_design_evidence_record(*, component: dict[str, Any],
                                 generation_manifest: dict[str, Any],
                                 acceptance_plan: dict[str, Any],
                                 validated_design: dict[str, Any]) -> dict[str, Any]:
    """Build a record linking a component, generated plan, and validated design."""
    if not isinstance(component, dict):
        raise EvidenceRegistryError("Component identity is required.")
    component_id = component.get("component_id")
    component_version = component.get("version")
    if not isinstance(component_id, str) or not component_id.strip():
        raise EvidenceRegistryError("Component ID is invalid.")
    if not isinstance(component_version, str) or not component_version.strip():
        raise EvidenceRegistryError("Component version is invalid.")
    source_digest = _require_digest(component.get("source_sha256"), "Component source digest")

    if not isinstance(generation_manifest, dict) or generation_manifest.get("manifest") != "alpha-component-generation-provenance":
        raise EvidenceRegistryError("A valid generation provenance manifest is required.")
    manifest_digest = _verify_self_digest(generation_manifest, "manifest_sha256", "Generation manifest digest")
    if generation_manifest.get("component_id") != component_id:
        raise EvidenceRegistryError("Generation manifest belongs to another component.")
    if not isinstance(generation_manifest.get("validation"), dict):
        raise EvidenceRegistryError("Generation manifest validation section is missing.")
    if generation_manifest["validation"].get("build_execution_permitted") is not False:
        raise EvidenceRegistryError("Generation manifest execution boundary is invalid.")

    if not isinstance(acceptance_plan, dict) or acceptance_plan.get("artifact") != "alpha-acceptance-test-design-plan":
        raise EvidenceRegistryError("A valid acceptance test plan is required.")
    plan_digest = _verify_self_digest(acceptance_plan, "plan_sha256", "Acceptance plan digest")
    if acceptance_plan.get("component_id") != component_id:
        raise EvidenceRegistryError("Acceptance plan belongs to another component.")
    if acceptance_plan.get("source_request_sha256") != generation_manifest.get("source_request_sha256"):
        raise EvidenceRegistryError("Acceptance plan and generation manifest have different request provenance.")

    if not isinstance(validated_design, dict) or validated_design.get("artifact") != "alpha-validated-test-design":
        raise EvidenceRegistryError("A validated declarative test design is required.")
    design_digest = _verify_self_digest(validated_design, "design_sha256", "Validated design digest")
    if validated_design.get("source_plan_sha256") != plan_digest:
        raise EvidenceRegistryError("Validated design is not bound to the acceptance plan.")
    validation = validated_design.get("validation")
    if not isinstance(validation, dict) or validation.get("tests_executed") is not False or validation.get("coverage_claimed") is not False:
        raise EvidenceRegistryError("Validated design contains an invalid execution or coverage claim.")

    plan_cases = acceptance_plan.get("cases")
    design_cases = validated_design.get("cases")
    if not isinstance(plan_cases, list) or not isinstance(design_cases, list) or not plan_cases or len(plan_cases) != len(design_cases):
        raise EvidenceRegistryError("Acceptance plan and validated design case counts differ.")
    plan_ids = [case.get("test_case_id") for case in plan_cases if isinstance(case, dict)]
    design_ids = [case.get("test_case_id") for case in design_cases if isinstance(case, dict)]
    if len(plan_ids) != len(plan_cases) or plan_ids != design_ids:
        raise EvidenceRegistryError("Validated design case identities do not match the plan.")
    criterion_ids = [case.get("criterion_id") for case in design_cases]
    if any(not isinstance(value, str) or not value for value in criterion_ids):
        raise EvidenceRegistryError("Criterion identity is invalid.")
    assertion_count = sum(len(case.get("assertions", [])) for case in design_cases)

    payload = {
        "evidence_type": "validated_test_design",
        "component_id": component_id,
        "component_version": component_version,
        "component_source_sha256": source_digest,
        "generation_manifest_sha256": manifest_digest,
        "acceptance_plan_sha256": plan_digest,
        "validated_design_sha256": design_digest,
        "case_ids": plan_ids,
        "criterion_ids": criterion_ids,
        "assertion_count": assertion_count,
        "design_status": "validated_declarative_design",
        "execution_status": "not_executed",
        "test_execution_performed": False,
        "runtime_behavior_verified": False,
        "coverage_established": False,
        "approval_status": "not_approved",
    }
    evidence_id = _sha256(payload)
    return {"evidence_id": evidence_id, **payload}


def register_component_design_evidence(*, component_dir: str | Path,
                                      components_root: str | Path,
                                      component_registry_path: str | Path,
                                      evidence_registry_path: str | Path,
                                      validated_design_path: str | Path) -> dict[str, Any]:
    """Verify a registered component snapshot and register an external validated design.

    The design document is deliberately stored outside the component tree so
    adding evidence cannot silently change the component source snapshot.
    """
    from alpha_component_registry import _tree_digest, list_components

    supplied = Path(component_dir).expanduser()
    if supplied.is_symlink():
        raise EvidenceRegistryError("Component directory must not be a symbolic link.")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise EvidenceRegistryError("Component directory is invalid.")

    manifest_path = root / "alpha-generation-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise EvidenceRegistryError("Generation manifest is missing or unsafe.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidenceRegistryError("Generation manifest is not valid UTF-8 JSON.") from exc
    if not isinstance(manifest, dict):
        raise EvidenceRegistryError("Generation manifest structure is invalid.")

    plan_artifacts = [
        item for item in manifest.get("artifacts", [])
        if isinstance(item, dict) and item.get("artifact_id") == "acceptance-test-plan"
    ]
    if len(plan_artifacts) != 1:
        raise EvidenceRegistryError("Manifest must identify exactly one acceptance test plan.")
    plan_relative = plan_artifacts[0].get("path")
    if not isinstance(plan_relative, str):
        raise EvidenceRegistryError("Acceptance plan path is invalid.")
    relative_plan = Path(plan_relative)
    if relative_plan.is_absolute() or any(part in {"", ".", ".."} for part in relative_plan.parts):
        raise EvidenceRegistryError("Acceptance plan path must be a normalized relative path.")
    plan_path = root / relative_plan
    try:
        resolved_plan = plan_path.resolve(strict=True)
        resolved_plan.relative_to(root)
    except (OSError, ValueError) as exc:
        raise EvidenceRegistryError("Acceptance plan path escapes the component root.") from exc
    if plan_path.is_symlink() or not resolved_plan.is_file():
        raise EvidenceRegistryError("Acceptance plan file is missing or unsafe.")
    try:
        plan = json.loads(resolved_plan.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidenceRegistryError("Acceptance plan is not valid UTF-8 JSON.") from exc
    if not isinstance(plan, dict):
        raise EvidenceRegistryError("Acceptance plan structure is invalid.")

    design_path = Path(validated_design_path).expanduser()
    if design_path.is_symlink() or not design_path.is_file():
        raise EvidenceRegistryError("Validated design file is missing or unsafe.")
    try:
        design = json.loads(design_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidenceRegistryError("Validated design is not valid UTF-8 JSON.") from exc
    if not isinstance(design, dict):
        raise EvidenceRegistryError("Validated design structure is invalid.")

    # Re-run the strict validator from the explicit raw design fields. The
    # evidence helper must not trust an artifact label or self-hash alone.
    from alpha_test_design_validator import validate_test_design, TestDesignValidationError
    if design.get("artifact") != "alpha-validated-test-design" or not isinstance(design.get("cases"), list):
        raise EvidenceRegistryError("Design is not a validated declarative design.")
    raw_design = {
        "schema_version": design.get("schema_version"),
        "source_plan_sha256": design.get("source_plan_sha256"),
        "cases": [
            {
                "test_case_id": case.get("test_case_id"),
                "criterion_id": case.get("criterion_id"),
                "preconditions": case.get("preconditions"),
                "steps": case.get("steps"),
                "expected_result": case.get("expected_result"),
                "assertions": case.get("assertions"),
            }
            for case in design["cases"] if isinstance(case, dict)
        ],
    }
    try:
        independently_validated = validate_test_design(test_plan=plan, design=raw_design)
    except TestDesignValidationError as exc:
        raise EvidenceRegistryError("Explicit test design failed independent validation.") from exc
    if independently_validated != design:
        raise EvidenceRegistryError("Validated design receipt does not match independent validation.")

    registered = [
        item for item in list_components(component_registry_path)
        if item.get("component_id") == manifest.get("component_id")
    ]
    supplied_components_root = Path(components_root).expanduser()
    if supplied_components_root.is_symlink():
        raise EvidenceRegistryError("Components root must not be a symbolic link.")
    resolved_components_root = supplied_components_root.resolve(strict=True)
    matching_locations = []
    for item in registered:
        expected_directory = (resolved_components_root / item["relative_path"]).resolve(strict=True)
        if expected_directory == root:
            matching_locations.append(item)
    if len(matching_locations) != 1:
        raise EvidenceRegistryError("Component registry does not contain one matching component snapshot.")
    component_record = matching_locations[0]
    live_digest, _, _ = _tree_digest(root)
    if live_digest != component_record.get("source_sha256"):
        raise EvidenceRegistryError("Live component source no longer matches its registered snapshot.")

    component = {
        "component_id": component_record["component_id"],
        "version": component_record["version"],
        "source_sha256": live_digest,
    }
    record = create_design_evidence_record(
        component=component,
        generation_manifest=manifest,
        acceptance_plan=plan,
        validated_design=design,
    )
    return _append_design_evidence(evidence_registry_path, record)


def _load(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise EvidenceRegistryError("Evidence registry must not be a symbolic link.")
    if not path.exists():
        return {"schema_version": 1, "records": []}
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REGISTRY_BYTES:
        raise EvidenceRegistryError("Evidence registry is not a regular file or exceeds its size limit.")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvidenceRegistryError("Evidence registry is not valid UTF-8 JSON.") from exc
    if not isinstance(document, dict) or set(document) != {"schema_version", "records"}:
        raise EvidenceRegistryError("Evidence registry structure is invalid.")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise EvidenceRegistryError("Unsupported evidence registry schema.")
    if not isinstance(document["records"], list) or len(document["records"]) > MAX_RECORDS:
        raise EvidenceRegistryError("Evidence registry record list is invalid.")
    seen = set()
    for record in document["records"]:
        if not isinstance(record, dict) or set(record) != _RECORD_KEYS:
            raise EvidenceRegistryError("Evidence registry contains an invalid record.")
        if record["evidence_id"] in seen or record["evidence_id"] != _sha256({k: v for k, v in record.items() if k != "evidence_id"}):
            raise EvidenceRegistryError("Evidence registry contains a duplicate or invalid evidence ID.")
        seen.add(record["evidence_id"])
        if record["evidence_type"] != "validated_test_design" or record["execution_status"] != "not_executed":
            raise EvidenceRegistryError("Unsupported evidence type or execution state.")
        if any(record[field] is not False for field in ("test_execution_performed", "runtime_behavior_verified", "coverage_established")):
            raise EvidenceRegistryError("Design-only evidence cannot claim execution or coverage.")
        if record["approval_status"] != "not_approved":
            raise EvidenceRegistryError("Design-only evidence cannot claim approval.")
    return document


def _append_design_evidence(registry_path: str | Path, record: dict[str, Any]) -> dict[str, Any]:
    """Private persistence primitive; callers must pass through full provenance validation."""
    if not isinstance(record, dict) or set(record) != _RECORD_KEYS:
        raise EvidenceRegistryError("Evidence record fields are incomplete or unknown.")
    if record.get("evidence_type") != "validated_test_design":
        raise EvidenceRegistryError("Only validated design evidence can be registered at this stage.")
    expected_id = _sha256({key: value for key, value in record.items() if key != "evidence_id"})
    if record.get("evidence_id") != expected_id:
        raise EvidenceRegistryError("Evidence ID does not match record content.")
    for field in ("component_source_sha256", "generation_manifest_sha256", "acceptance_plan_sha256", "validated_design_sha256"):
        _require_digest(record.get(field), field)
    if record.get("execution_status") != "not_executed" or record.get("test_execution_performed") is not False:
        raise EvidenceRegistryError("Execution evidence cannot be registered through the design-only API.")
    if record.get("runtime_behavior_verified") is not False or record.get("coverage_established") is not False or record.get("approval_status") != "not_approved":
        raise EvidenceRegistryError("Design-only record cannot claim runtime verification, coverage, or approval.")

    path = Path(registry_path).expanduser()
    if not path.is_absolute():
        raise EvidenceRegistryError("Evidence registry path must be absolute.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise EvidenceRegistryError("Evidence registry path must not traverse a symbolic link.")
    lock_path = path.with_name(path.name + ".lock")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        document = _load(path)
        for existing in document["records"]:
            if existing["evidence_id"] == record["evidence_id"]:
                if existing == record:
                    return existing
                raise EvidenceRegistryError("Evidence ID collision with different content.")
        if len(document["records"]) >= MAX_RECORDS:
            raise EvidenceRegistryError("Evidence registry record limit reached.")
        document["records"].append(record)
        document["records"].sort(key=lambda item: item["evidence_id"])
        fd, temporary = tempfile.mkstemp(prefix=".alpha-evidence-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(document, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
        return record
    finally:
        os.close(lock_fd)


def list_design_evidence(registry_path: str | Path) -> list[dict[str, Any]]:
    """Return validated design metadata; no execution state is inferred."""
    return list(_load(Path(registry_path).expanduser())["records"])
