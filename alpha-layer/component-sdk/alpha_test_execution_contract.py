"""Prepare a fail-closed, non-executable test execution request.

This module binds a validated declarative test design to the registered
component snapshot. It does not execute tests, spawn processes, load test
code, or grant execution permission.
"""
from __future__ import annotations

import hashlib
import json
import re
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
