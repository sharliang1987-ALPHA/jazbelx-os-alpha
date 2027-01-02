"""Validate explicit, human-authored acceptance test designs.

The validator never derives test steps, expected outcomes, assertions, or
executable code from natural-language acceptance criteria. It accepts only a
strict declarative design document and binds it to an existing test plan.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


_ALLOWED_OPERATORS = {
    "equals",
    "not_equals",
    "is_true",
    "is_false",
    "is_none",
    "is_not_none",
    "contains",
    "length_equals",
    "raises_error",
}
_REQUIRED_TOP_LEVEL = {"schema_version", "source_plan_sha256", "cases"}
_REQUIRED_CASE_KEYS = {
    "test_case_id",
    "criterion_id",
    "preconditions",
    "steps",
    "expected_result",
    "assertions",
}
_REQUIRED_ASSERTION_KEYS = {"assertion_id", "subject", "operator", "expected"}


class TestDesignValidationError(ValueError):
    """An explicit test design violates the declarative test-design contract."""


def _digest(value: dict[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _nonempty_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TestDesignValidationError(f"{label} must be a non-empty string.")
    if value != value.strip():
        raise TestDesignValidationError(f"{label} must not contain surrounding whitespace.")
    return value


def validate_test_design(*, test_plan: dict[str, Any],
                         design: dict[str, Any]) -> dict[str, Any]:
    """Validate explicit case designs and return a deterministic validation receipt."""
    if not isinstance(test_plan, dict) or test_plan.get("artifact") != "alpha-acceptance-test-design-plan":
        raise TestDesignValidationError("A valid acceptance test plan is required.")
    if not isinstance(design, dict) or set(design) != _REQUIRED_TOP_LEVEL:
        raise TestDesignValidationError("Test design document has missing or unknown top-level fields.")
    if type(design.get("schema_version")) is not int or design.get("schema_version") != 1:
        raise TestDesignValidationError("Unsupported test design schema version.")
    plan_digest = test_plan.get("plan_sha256")
    if not isinstance(plan_digest, str) or len(plan_digest) != 64 or any(c not in "0123456789abcdef" for c in plan_digest):
        raise TestDesignValidationError("Test plan digest is invalid.")
    plan_payload = dict(test_plan)
    plan_payload.pop("plan_sha256", None)
    if _digest(plan_payload) != plan_digest:
        raise TestDesignValidationError("Test plan content does not match its canonical digest.")
    if design.get("source_plan_sha256") != plan_digest:
        raise TestDesignValidationError("Test design is not bound to the supplied test plan.")

    plan_cases = test_plan.get("cases")
    cases = design.get("cases")
    if not isinstance(plan_cases, list) or not plan_cases:
        raise TestDesignValidationError("Test plan has no acceptance cases.")
    if not isinstance(cases, list) or not cases:
        raise TestDesignValidationError("At least one explicit test case design is required.")

    planned = {}
    for item in plan_cases:
        if not isinstance(item, dict):
            raise TestDesignValidationError("Test plan contains a malformed case.")
        case_id = item.get("test_case_id")
        criterion_id = item.get("criterion_id")
        if not isinstance(case_id, str) or not case_id.strip() or not isinstance(criterion_id, str) or not criterion_id.strip() or case_id in planned:
            raise TestDesignValidationError("Test plan contains invalid or duplicate identifiers.")
        planned[case_id] = criterion_id

    seen_cases: set[str] = set()
    covered_criteria: set[str] = set()
    assertion_count = 0
    normalized_cases = []
    for case in cases:
        if not isinstance(case, dict) or set(case) != _REQUIRED_CASE_KEYS:
            raise TestDesignValidationError("Test case has missing or unknown fields.")
        case_id = _nonempty_text(case.get("test_case_id"), "test_case_id")
        criterion_id = _nonempty_text(case.get("criterion_id"), "criterion_id")
        if case_id in seen_cases:
            raise TestDesignValidationError("Duplicate test_case_id.")
        if case_id not in planned or planned[case_id] != criterion_id:
            raise TestDesignValidationError("Test case does not map to its planned acceptance criterion.")
        seen_cases.add(case_id)
        covered_criteria.add(criterion_id)

        preconditions = case.get("preconditions")
        steps = case.get("steps")
        assertions = case.get("assertions")
        if not isinstance(preconditions, list) or not all(isinstance(x, str) and x.strip() for x in preconditions):
            raise TestDesignValidationError("Preconditions must be an array of non-empty strings.")
        if not isinstance(steps, list) or not steps or not all(isinstance(x, str) and x.strip() for x in steps):
            raise TestDesignValidationError("At least one explicit test step is required.")
        expected_result = _nonempty_text(case.get("expected_result"), "expected_result")
        if not isinstance(assertions, list) or not assertions:
            raise TestDesignValidationError("At least one declarative assertion is required.")

        normalized_assertions = []
        assertion_ids: set[str] = set()
        for assertion in assertions:
            if not isinstance(assertion, dict) or set(assertion) != _REQUIRED_ASSERTION_KEYS:
                raise TestDesignValidationError("Assertion has missing or unknown fields.")
            assertion_id = _nonempty_text(assertion.get("assertion_id"), "assertion_id")
            subject = _nonempty_text(assertion.get("subject"), "assertion subject")
            operator = assertion.get("operator")
            if assertion_id in assertion_ids:
                raise TestDesignValidationError("Duplicate assertion_id within a test case.")
            if not isinstance(operator, str) or operator not in _ALLOWED_OPERATORS:
                raise TestDesignValidationError("Assertion operator is not allowlisted.")
            expected = assertion.get("expected")
            if isinstance(expected, (dict, list)):
                raise TestDesignValidationError("Assertion expected value must be a JSON scalar.")
            if operator in {"is_true", "is_false", "is_none", "is_not_none", "raises_error"} and expected is not None:
                raise TestDesignValidationError("This assertion operator requires expected=null.")
            assertion_ids.add(assertion_id)
            normalized_assertions.append({
                "assertion_id": assertion_id,
                "subject": subject,
                "operator": operator,
                "expected": expected,
            })
            assertion_count += 1

        normalized_cases.append({
            "test_case_id": case_id,
            "criterion_id": criterion_id,
            "preconditions": list(preconditions),
            "steps": list(steps),
            "expected_result": expected_result,
            "assertions": normalized_assertions,
            "design_status": "validated_declarative_design",
            "execution_status": "not_executed",
            "coverage_established": False,
        })

    if seen_cases != set(planned):
        missing_cases = sorted(set(planned) - seen_cases)
        raise TestDesignValidationError("Every planned test case needs a design; missing: " + ", ".join(missing_cases))
    planned_criteria = set(planned.values())
    if covered_criteria != planned_criteria:
        missing = sorted(planned_criteria - covered_criteria)
        raise TestDesignValidationError("Every planned acceptance criterion needs a design; missing: " + ", ".join(missing))

    document: dict[str, Any] = {
        "schema_version": 1,
        "artifact": "alpha-validated-test-design",
        "source_plan_sha256": plan_digest,
        "cases": normalized_cases,
        "validation": {
            "case_count": len(normalized_cases),
            "criterion_count": len(covered_criteria),
            "assertion_count": assertion_count,
            "unknown_fields_rejected": True,
            "operators_allowlisted": True,
            "all_acceptance_criteria_mapped": True,
            "test_code_generated": False,
            "tests_executed": False,
            "runtime_behavior_verified": False,
            "coverage_claimed": False,
        },
    }
    document["design_sha256"] = _digest(document)
    return document
