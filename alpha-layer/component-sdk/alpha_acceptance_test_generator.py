"""Generate a deterministic acceptance-test design plan from declared criteria.

This module does not infer test steps or expected behavior from natural-language
criteria. It creates traceable design obligations that require explicit test
design before executable tests can be written or run.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any


OUTPUT_NAME = "alpha_acceptance_test_plan.json"


class AcceptanceTestPlanError(ValueError):
    """The request or specification cannot produce a safe test plan."""


def _canonical_digest(value: dict[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def generate_acceptance_test_plan(*, component_dir: str | Path,
                                  request: dict[str, Any],
                                  specification: dict[str, Any]) -> dict[str, Any]:
    """Create a non-executable test design plan, preserving declared criteria verbatim."""
    supplied = Path(component_dir).expanduser()
    if supplied.is_symlink():
        raise AcceptanceTestPlanError("Component directory must not be a symbolic link.")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise AcceptanceTestPlanError("Component path must be a directory.")
    if not isinstance(request, dict) or not isinstance(specification, dict):
        raise AcceptanceTestPlanError("Normalized request and technical specification are required.")
    request_digest = request.get("request_sha256")
    if not isinstance(request_digest, str) or len(request_digest) != 64:
        raise AcceptanceTestPlanError("Request digest is invalid.")
    if specification.get("source_request_sha256") != request_digest:
        raise AcceptanceTestPlanError("Specification does not belong to the supplied request.")
    criteria = specification.get("requirements", {}).get("acceptance")
    if not isinstance(criteria, list) or not criteria:
        raise AcceptanceTestPlanError("At least one acceptance criterion is required.")

    cases = []
    for index, criterion in enumerate(criteria, start=1):
        if not isinstance(criterion, dict):
            raise AcceptanceTestPlanError("Acceptance criterion record is malformed.")
        criterion_id = criterion.get("criterion_id")
        statement = criterion.get("statement")
        if not isinstance(criterion_id, str) or not criterion_id:
            raise AcceptanceTestPlanError("Acceptance criterion ID is invalid.")
        if not isinstance(statement, str) or not statement.strip():
            raise AcceptanceTestPlanError("Acceptance criterion statement is invalid.")
        cases.append({
            "test_case_id": f"AT-{index:03d}",
            "criterion_id": criterion_id,
            "criterion_statement": statement,
            "design_status": "design_required",
            "test_kind": "acceptance",
            "preconditions": [],
            "steps": [],
            "expected_result": None,
            "assertions": [],
            "execution_status": "not_executed",
            "execution_evidence": None,
            "coverage_established": False,
        })

    document: dict[str, Any] = {
        "schema_version": 1,
        "artifact": "alpha-acceptance-test-design-plan",
        "component_id": (request.get("component") or {}).get("component_id"),
        "source_request_sha256": request_digest,
        "technical_specification_sha256": specification.get("specification_sha256"),
        "cases": cases,
        "policy": {
            "natural_language_semantics_inferred": False,
            "test_steps_invented": False,
            "expected_behavior_invented": False,
            "executable_tests_generated": False,
            "tests_executed": False,
            "coverage_claimed": False,
        },
    }
    document["plan_sha256"] = _canonical_digest(document)

    tests_dir = root / "tests"
    if tests_dir.is_symlink():
        raise AcceptanceTestPlanError("Component tests directory must not be a symbolic link.")
    if not tests_dir.exists():
        tests_dir.mkdir(mode=0o700)
    if not tests_dir.is_dir():
        raise AcceptanceTestPlanError("Component tests path must be a directory.")
    target = tests_dir / OUTPUT_NAME
    temporary = tests_dir / (OUTPUT_NAME + ".tmp")
    if target.exists() or target.is_symlink() or temporary.exists() or temporary.is_symlink():
        raise AcceptanceTestPlanError("Acceptance test plan path already exists; refusing to overwrite.")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        info = temporary.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise AcceptanceTestPlanError("Temporary test plan is not a regular file.")
        os.link(temporary, target, follow_symlinks=False)
        temporary.unlink()
        directory_fd = os.open(tests_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise AcceptanceTestPlanError("Acceptance test plan could not be published atomically.") from exc

    raw = target.read_bytes()
    return {
        "status": "GENERATED_ACCEPTANCE_TEST_PLAN",
        "generated_file": str(target),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "plan_sha256": document["plan_sha256"],
        "case_count": len(cases),
        "executable_tests_generated": False,
        "tests_executed": False,
        "coverage_established": False,
    }
