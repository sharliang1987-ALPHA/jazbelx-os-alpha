from __future__ import annotations

import sys
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_test_design_validator import TestDesignValidationError, validate_test_design


class TestDesignValidatorTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "artifact": "alpha-acceptance-test-design-plan",
            "plan_sha256": "a" * 64,
            "cases": [
                {"test_case_id": "AT-001", "criterion_id": "AC-001"},
                {"test_case_id": "AT-002", "criterion_id": "AC-002"},
            ],
        }
        self.design = {
            "schema_version": 1,
            "source_plan_sha256": "a" * 64,
            "cases": [
                {
                    "test_case_id": "AT-001",
                    "criterion_id": "AC-001",
                    "preconditions": ["Component is initialized."],
                    "steps": ["Invoke the declared operation with input 4."],
                    "expected_result": "The operation returns 8.",
                    "assertions": [
                        {"assertion_id": "AS-001", "subject": "result", "operator": "equals", "expected": 8}
                    ],
                },
                {
                    "test_case_id": "AT-002",
                    "criterion_id": "AC-002",
                    "preconditions": ["Component is initialized."],
                    "steps": ["Invoke the declared operation with invalid input."],
                    "expected_result": "The operation rejects the input.",
                    "assertions": [
                        {"assertion_id": "AS-002", "subject": "error", "operator": "raises_error", "expected": None}
                    ],
                },
            ],
        }

    def test_accepts_explicit_design_and_preserves_non_execution_boundary(self):
        result = validate_test_design(test_plan=self.plan, design=self.design)
        self.assertEqual(result["artifact"], "alpha-validated-test-design")
        self.assertEqual(result["validation"]["case_count"], 2)
        self.assertEqual(result["validation"]["assertion_count"], 2)
        self.assertTrue(result["validation"]["all_acceptance_criteria_mapped"])
        self.assertFalse(result["validation"]["test_code_generated"])
        self.assertFalse(result["validation"]["tests_executed"])
        self.assertFalse(result["validation"]["coverage_claimed"])
        self.assertEqual(result["cases"][0]["design_status"], "validated_declarative_design")
        self.assertEqual(result["cases"][0]["execution_status"], "not_executed")
        self.assertEqual(result["cases"][0]["steps"], self.design["cases"][0]["steps"])

    def test_rejects_design_bound_to_another_plan(self):
        bad = {**self.design, "source_plan_sha256": "b" * 64}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)

    def test_rejects_unknown_top_level_fields(self):
        bad = {**self.design, "free_form_code": "run this"}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)

    def test_rejects_unallowlisted_assertion_operator(self):
        bad = {
            **self.design,
            "cases": [
                {**self.design["cases"][0], "assertions": [
                    {"assertion_id": "AS-001", "subject": "result", "operator": "python_eval", "expected": "anything"}
                ]},
                self.design["cases"][1],
            ],
        }
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)

    def test_rejects_case_mapped_to_wrong_criterion(self):
        bad = {**self.design, "cases": [
            {**self.design["cases"][0], "criterion_id": "AC-002"},
            self.design["cases"][1],
        ]}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)

    def test_requires_every_acceptance_criterion_to_be_designed(self):
        bad = {**self.design, "cases": [self.design["cases"][0]]}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)

    def test_rejects_missing_steps_or_assertions(self):
        no_steps = {**self.design, "cases": [
            {**self.design["cases"][0], "steps": []}, self.design["cases"][1]
        ]}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=no_steps)
        no_assertions = {**self.design, "cases": [
            {**self.design["cases"][0], "assertions": []}, self.design["cases"][1]
        ]}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=no_assertions)

    def test_rejects_executable_or_structured_expected_values(self):
        bad = {**self.design, "cases": [
            {**self.design["cases"][0], "assertions": [
                {"assertion_id": "AS-001", "subject": "result", "operator": "equals", "expected": {"code": "execute"}}
            ]},
            self.design["cases"][1],
        ]}
        with self.assertRaises(TestDesignValidationError):
            validate_test_design(test_plan=self.plan, design=bad)


if __name__ == "__main__":
    unittest.main()
