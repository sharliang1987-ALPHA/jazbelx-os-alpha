from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_test_design_validator import validate_test_design
from alpha_test_execution_contract import (
    TestExecutionContractError,
    prepare_test_execution_request,
)


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class TestExecutionContractTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "schema_version": 1,
            "artifact": "alpha-acceptance-test-design-plan",
            "component_id": "org.jazbelx.example",
            "source_request_sha256": "2" * 64,
            "cases": [{"test_case_id": "AT-001", "criterion_id": "AC-001"}],
        }
        self.plan["plan_sha256"] = digest(self.plan)
        raw_design = {
            "schema_version": 1,
            "source_plan_sha256": self.plan["plan_sha256"],
            "cases": [{
                "test_case_id": "AT-001",
                "criterion_id": "AC-001",
                "preconditions": ["Component is initialized."],
                "steps": ["Invoke the declared operation."],
                "expected_result": "The operation returns the expected value.",
                "assertions": [{
                    "assertion_id": "AS-001",
                    "subject": "result",
                    "operator": "equals",
                    "expected": 2,
                }],
            }],
        }
        self.design = validate_test_design(test_plan=self.plan, design=raw_design)
        self.component = {
            "component_id": "org.jazbelx.example",
            "version": "0.1.0",
            "source_sha256": "1" * 64,
        }

    def _prepare(self, **overrides):
        args = {
            "component": self.component,
            "acceptance_plan": self.plan,
            "validated_design": self.design,
            "runtime_profile_id": "alpha-runtime-v1",
            "test_runner_id": "alpha-test-runner-v1",
            "isolation_profile_id": "alpha-isolation-v1",
            "timeout_seconds": 120,
            "memory_limit_bytes": 268435456,
            "output_limit_bytes": 1048576,
        }
        args.update(overrides)
        return prepare_test_execution_request(**args)

    def test_creates_deterministic_blocked_request(self):
        first = self._prepare()
        second = self._prepare()
        self.assertEqual(first, second)
        self.assertEqual(first["artifact"], "alpha-test-execution-request")
        self.assertFalse(first["policy"]["test_code_execution_permitted"])
        self.assertFalse(first["policy"]["execution_authorized"])
        self.assertFalse(first["policy"]["execution_performed"])
        self.assertFalse(first["policy"]["network_enabled"])
        self.assertEqual(
            first["readiness"]["execution_status"],
            "BLOCKED_PENDING_TRUSTED_RUNTIME_AND_GUARDIAN_ADMISSION",
        )
        self.assertEqual(first["test_case_ids"], ["AT-001"])
        self.assertEqual(first["component"]["source_sha256"], self.component["source_sha256"])

    def test_rejects_tampered_design_receipt(self):
        bad = dict(self.design)
        bad["validation"] = {**bad["validation"], "tests_executed": True}
        bad.pop("design_sha256")
        bad["design_sha256"] = digest(bad)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(validated_design=bad)

    def test_rejects_design_bound_to_another_plan(self):
        other_plan = dict(self.plan)
        other_plan["cases"] = [{"test_case_id": "AT-002", "criterion_id": "AC-002"}]
        other_plan.pop("plan_sha256")
        other_plan["plan_sha256"] = digest(other_plan)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(acceptance_plan=other_plan)

    def test_rejects_invalid_resource_limits(self):
        with self.assertRaises(TestExecutionContractError):
            self._prepare(timeout_seconds=True)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(memory_limit_bytes=0)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(output_limit_bytes=1 << 31)

    def test_rejects_invalid_component_digest(self):
        bad_component = {**self.component, "source_sha256": "not-a-digest"}
        with self.assertRaises(TestExecutionContractError):
            self._prepare(component=bad_component)


if __name__ == "__main__":
    unittest.main()
