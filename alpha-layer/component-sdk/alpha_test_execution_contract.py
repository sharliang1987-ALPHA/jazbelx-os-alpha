"""Prepare a fail-closed, non-executable test execution request.

This module binds a validated declarative test design to the registered
component snapshot. It does not execute tests, spawn processes, load test
code, or grant execution permission.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from typing import Any

from alpha_test_design_validator import validate_test_design, TestDesignValidationError


_DIGEST = re.compile(r"[0-9a-f]{64}")
_REQUIRED_DESIGN_KEYS = {
    "schema_version", "artifact", "source_plan_sha256", "cases",
    "validation", "design_sha256",
}


class TestExecutionContractError(ValueError):
    """A test execution request is malformed or cannot be safely bound."""


def _digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _read_regular_file_no_follow(path: Any, *, label: str, max_bytes: int = 4 * 1024 * 1024) -> bytes:
    """Read a bounded regular file through an O_NOFOLLOW descriptor."""
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise TestExecutionContractError(f"{label} cannot be opened safely.") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            raise TestExecutionContractError(f"{label} is not a regular file or exceeds its size limit.")
        chunks = []
        remaining = max_bytes + 1
        while remaining:
            chunk = os.read(descriptor, min(1024 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) > max_bytes:
            raise TestExecutionContractError(f"{label} exceeds its size limit.")
        return data
    finally:
        os.close(descriptor)


def prepare_test_execution_request(*, component: dict[str, Any],
                                   acceptance_plan: dict[str, Any],
                                   validated_design: dict[str, Any],
                                   runtime_profile_id: str,
                                   test_runner_id: str,
                                   isolation_profile_id: str,
                                   timeout_seconds: int,
                                   memory_limit_bytes: int,
                                   output_limit_bytes: int) -> dict[str, Any]:
    """Bind design and snapshot identities while keeping execution prohibited."""
    if not isinstance(component, dict):
        raise TestExecutionContractError("Registered component identity is required.")
    component_id = component.get("component_id")
    component_version = component.get("version")
    source_digest = component.get("source_sha256")
    if not isinstance(component_id, str) or not component_id.strip():
        raise TestExecutionContractError("Component ID is invalid.")
    if not isinstance(component_version, str) or not component_version.strip():
        raise TestExecutionContractError("Component version is invalid.")
    if not isinstance(source_digest, str) or not _DIGEST.fullmatch(source_digest):
        raise TestExecutionContractError("Registered component source digest is invalid.")

    if not isinstance(validated_design, dict) or set(validated_design) != _REQUIRED_DESIGN_KEYS:
        raise TestExecutionContractError("A validator-issued design receipt is required.")
    supplied_design_digest = validated_design.get("design_sha256")
    payload = dict(validated_design)
    payload.pop("design_sha256", None)
    if not isinstance(supplied_design_digest, str) or not _DIGEST.fullmatch(supplied_design_digest):
        raise TestExecutionContractError("Design digest is invalid.")
    if _digest(payload) != supplied_design_digest:
        raise TestExecutionContractError("Design receipt digest does not match its content.")

    raw_design = {
        "schema_version": validated_design.get("schema_version"),
        "source_plan_sha256": validated_design.get("source_plan_sha256"),
        "cases": [{
            "test_case_id": case.get("test_case_id"),
            "criterion_id": case.get("criterion_id"),
            "preconditions": case.get("preconditions"),
            "steps": case.get("steps"),
            "expected_result": case.get("expected_result"),
            "assertions": [{
                "assertion_id": assertion.get("assertion_id"),
                "subject": assertion.get("subject"),
                "operator": assertion.get("operator"),
                "expected": assertion.get("expected"),
            } for assertion in case.get("assertions", [])],
        } for case in validated_design.get("cases", []) if isinstance(case, dict)],
    }
    try:
        independently_validated = validate_test_design(test_plan=acceptance_plan, design=raw_design)
    except (TestDesignValidationError, TypeError, AttributeError) as exc:
        raise TestExecutionContractError("Design failed independent validation against the acceptance plan.") from exc
    if independently_validated != validated_design:
        raise TestExecutionContractError("Design receipt differs from independent validation.")

    for value, label in (
        (runtime_profile_id, "runtime_profile_id"),
        (test_runner_id, "test_runner_id"),
        (isolation_profile_id, "isolation_profile_id"),
    ):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise TestExecutionContractError(f"{label} must be a non-empty exact identifier.")
    for value, label, maximum in (
        (timeout_seconds, "timeout_seconds", 86400),
        (memory_limit_bytes, "memory_limit_bytes", 1 << 50),
        (output_limit_bytes, "output_limit_bytes", 1 << 30),
    ):
        if type(value) is not int or value <= 0 or value > maximum:
            raise TestExecutionContractError(f"{label} is outside its allowed numeric bounds.")

    plan_digest = acceptance_plan.get("plan_sha256") if isinstance(acceptance_plan, dict) else None
    if not isinstance(plan_digest, str) or not _DIGEST.fullmatch(plan_digest):
        raise TestExecutionContractError("Acceptance plan digest is invalid.")

    request = {
        "schema_version": 1,
        "artifact": "alpha-test-execution-request",
        "component": {
            "component_id": component_id,
            "version": component_version,
            "source_sha256": source_digest,
        },
        "acceptance_plan_sha256": plan_digest,
        "validated_design_sha256": supplied_design_digest,
        "test_case_ids": [case["test_case_id"] for case in validated_design["cases"]],
        "runtime_profile_id": runtime_profile_id,
        "test_runner_id": test_runner_id,
        "isolation_profile_id": isolation_profile_id,
        "resource_limits": {
            "timeout_seconds": timeout_seconds,
            "memory_limit_bytes": memory_limit_bytes,
            "output_limit_bytes": output_limit_bytes,
        },
        "policy": {
            "network_enabled": False,
            "host_fallback_allowed": False,
            "test_code_execution_permitted": False,
            "process_spawn_permitted": False,
            "execution_authorized": False,
            "execution_performed": False,
            "results_claimed": False,
            "coverage_claimed": False,
        },
        "readiness": {
            "design_validated": True,
            "component_snapshot_bound": True,
            "runtime_profile_verified": False,
            "test_runner_verified": False,
            "isolation_profile_verified": False,
            "guardian_admission_verified": False,
            "execution_status": "BLOCKED_PENDING_TRUSTED_RUNTIME_AND_GUARDIAN_ADMISSION",
        },
    }
    request["request_sha256"] = _digest(request)
    return request


def prepare_registered_test_execution_request(*, component_dir: str,
                                               components_root: str,
                                               component_registry_path: str,
                                               validated_design_path: str,
                                               runtime_profile_id: str,
                                               test_runner_id: str,
                                               isolation_profile_id: str,
                                               timeout_seconds: int,
                                               memory_limit_bytes: int,
                                               output_limit_bytes: int) -> dict[str, Any]:
    """Verify the live registered snapshot and manifest before preparing a blocked request."""
    from pathlib import Path
    from alpha_component_registry import _tree_digest, list_components

    supplied = Path(component_dir).expanduser()
    root_input = Path(components_root).expanduser()
    if supplied.is_symlink() or root_input.is_symlink():
        raise TestExecutionContractError("Component paths must not be symbolic links.")
    root = supplied.resolve(strict=True)
    components_base = root_input.resolve(strict=True)
    if not root.is_dir() or not components_base.is_dir():
        raise TestExecutionContractError("Component or components root is invalid.")

    try:
        root.relative_to(components_base)
    except ValueError as exc:
        raise TestExecutionContractError("Component directory escapes the approved components root.") from exc

    matches = []
    for item in list_components(component_registry_path):
        if not isinstance(item, dict) or not isinstance(item.get("relative_path"), str):
            continue
        relative_component = Path(item["relative_path"])
        if (relative_component.is_absolute()
                or not relative_component.parts
                or any(part in {"", ".", ".."} for part in relative_component.parts)):
            raise TestExecutionContractError("Registered component path is not normalized and relative.")
        candidate_input = components_base / relative_component
        current = components_base
        for part in relative_component.parts:
            current = current / part
            if current.is_symlink():
                raise TestExecutionContractError("Registered component path contains a symbolic link.")
        try:
            candidate = candidate_input.resolve(strict=True)
            candidate.relative_to(components_base)
        except (OSError, ValueError) as exc:
            raise TestExecutionContractError("Registered component path escapes the approved root.") from exc
        if candidate == root:
            matches.append(item)
    if len(matches) != 1:
        raise TestExecutionContractError("Component does not resolve to exactly one registered snapshot.")
    registered = matches[0]
    live_digest, _, _ = _tree_digest(root)
    if live_digest != registered.get("source_sha256"):
        raise TestExecutionContractError("Live component source differs from its registered snapshot.")

    manifest_path = root / "alpha-generation-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise TestExecutionContractError("Generation manifest is missing or unsafe.")
    try:
        manifest_bytes = _read_regular_file_no_follow(manifest_path, label="Generation manifest")
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TestExecutionContractError("Generation manifest cannot be read as JSON.") from exc
    if not isinstance(manifest, dict):
        raise TestExecutionContractError("Generation manifest structure is invalid.")
    manifest_digest = manifest.get("manifest_sha256")
    manifest_payload = dict(manifest)
    manifest_payload.pop("manifest_sha256", None)
    if not isinstance(manifest_digest, str) or not _DIGEST.fullmatch(manifest_digest):
        raise TestExecutionContractError("Generation manifest digest is invalid.")
    if _digest(manifest_payload) != manifest_digest:
        raise TestExecutionContractError("Generation manifest digest does not match its content.")
    if (manifest.get("schema_version") != 1
            or manifest.get("manifest") != "alpha-component-generation-provenance"
            or manifest.get("component_id") != registered.get("component_id")):
        raise TestExecutionContractError("Generation manifest identity or schema does not match the registered component.")
    request_digest = manifest.get("source_request_sha256")
    if not isinstance(request_digest, str) or not _DIGEST.fullmatch(request_digest):
        raise TestExecutionContractError("Manifest source request digest is invalid.")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise TestExecutionContractError("Manifest artifact list is invalid.")
    plan_entries = [
        item for item in artifacts
        if isinstance(item, dict) and item.get("artifact_id") == "acceptance-test-plan"
    ]
    if len(plan_entries) != 1 or not isinstance(plan_entries[0].get("path"), str):
        raise TestExecutionContractError("Manifest must identify exactly one acceptance test plan.")
    plan_entry = plan_entries[0]
    if (not isinstance(plan_entry.get("sha256"), str)
            or not _DIGEST.fullmatch(plan_entry["sha256"])
            or type(plan_entry.get("size_bytes")) is not int
            or plan_entry["size_bytes"] < 0
            or plan_entry.get("input_reference") != "request.requirements.acceptance_criteria"
            or plan_entry.get("execution_status") != "generated_not_executed"):
        raise TestExecutionContractError("Acceptance test plan artifact metadata is invalid.")
    relative = Path(plan_entries[0]["path"])
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise TestExecutionContractError("Acceptance plan path is not normalized and relative.")
    plan_path = root / relative
    try:
        resolved_plan = plan_path.resolve(strict=True)
        resolved_plan.relative_to(root)
    except (OSError, ValueError) as exc:
        raise TestExecutionContractError("Acceptance plan path escapes the component root.") from exc
    if plan_path.is_symlink() or not resolved_plan.is_file():
        raise TestExecutionContractError("Acceptance plan file is missing or unsafe.")
    try:
        plan_bytes = _read_regular_file_no_follow(resolved_plan, label="Acceptance plan")
        plan = json.loads(plan_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TestExecutionContractError("Acceptance plan cannot be read as JSON.") from exc
    if hashlib.sha256(plan_bytes).hexdigest() != plan_entry["sha256"]:
        raise TestExecutionContractError("Acceptance plan file digest differs from the generation manifest.")
    if len(plan_bytes) != plan_entry["size_bytes"]:
        raise TestExecutionContractError("Acceptance plan file size differs from the generation manifest.")
    if not isinstance(plan, dict):
        raise TestExecutionContractError("Acceptance plan structure is invalid.")
    plan_digest = plan.get("plan_sha256")
    plan_payload = dict(plan)
    plan_payload.pop("plan_sha256", None)
    if not isinstance(plan_digest, str) or not _DIGEST.fullmatch(plan_digest):
        raise TestExecutionContractError("Acceptance plan digest is invalid.")
    if _digest(plan_payload) != plan_digest:
        raise TestExecutionContractError("Acceptance plan digest does not match its content.")
    if (plan.get("component_id") != registered.get("component_id")
            or plan.get("source_request_sha256") != request_digest):
        raise TestExecutionContractError("Acceptance plan identity does not match its generation manifest.")

    design_path = Path(validated_design_path).expanduser()
    if design_path.is_symlink() or not design_path.is_file():
        raise TestExecutionContractError("Validated design file is missing or unsafe.")
    try:
        design_bytes = _read_regular_file_no_follow(design_path, label="Validated design")
        design = json.loads(design_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TestExecutionContractError("Validated design cannot be read as JSON.") from exc
    return prepare_test_execution_request(
        component={
            "component_id": registered.get("component_id"),
            "version": registered.get("version"),
            "source_sha256": live_digest,
        },
        acceptance_plan=plan,
        validated_design=design,
        runtime_profile_id=runtime_profile_id,
        test_runner_id=test_runner_id,
        isolation_profile_id=isolation_profile_id,
        timeout_seconds=timeout_seconds,
        memory_limit_bytes=memory_limit_bytes,
        output_limit_bytes=output_limit_bytes,
    )
