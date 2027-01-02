from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_acceptance_test_generator import (
    OUTPUT_NAME,
    AcceptanceTestPlanError,
    generate_acceptance_test_plan,
)


class AcceptanceTestPlanGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "component"
        self.root.mkdir()
        self.request = {
            "request_sha256": "a" * 64,
            "component": {"component_id": "org.alpha.example"},
        }
        self.specification = {
            "source_request_sha256": "a" * 64,
            "specification_sha256": "b" * 64,
            "requirements": {
                "acceptance": [
                    {"criterion_id": "AC-001", "statement": "The declared operation returns the expected value."},
                    {"criterion_id": "AC-002", "statement": "Invalid input is rejected."},
                ]
            },
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_generates_deterministic_non_executable_cases_bound_to_criteria(self):
        result = generate_acceptance_test_plan(
            component_dir=self.root,
            request=self.request,
            specification=self.specification,
        )
        self.assertEqual(result["status"], "GENERATED_ACCEPTANCE_TEST_PLAN")
        self.assertEqual(result["case_count"], 2)
        self.assertFalse(result["executable_tests_generated"])
        self.assertFalse(result["tests_executed"])
        self.assertFalse(result["coverage_established"])
        plan = json.loads(Path(result["generated_file"]).read_text(encoding="utf-8"))
        self.assertEqual(
            [(case["test_case_id"], case["criterion_id"]) for case in plan["cases"]],
            [("AT-001", "AC-001"), ("AT-002", "AC-002")],
        )
        self.assertEqual(plan["cases"][0]["criterion_statement"], self.specification["requirements"]["acceptance"][0]["statement"])
        self.assertEqual(plan["cases"][0]["design_status"], "design_required")
        self.assertEqual(plan["cases"][0]["steps"], [])
        self.assertIsNone(plan["cases"][0]["expected_result"])
        self.assertFalse(plan["policy"]["natural_language_semantics_inferred"])
        self.assertFalse(plan["policy"]["executable_tests_generated"])
        raw = Path(result["generated_file"]).read_bytes()
        self.assertEqual(result["source_sha256"], hashlib.sha256(raw).hexdigest())

    def test_rejects_specification_from_another_request(self):
        bad = dict(self.specification, source_request_sha256="c" * 64)
        with self.assertRaises(AcceptanceTestPlanError):
            generate_acceptance_test_plan(
                component_dir=self.root,
                request=self.request,
                specification=bad,
            )

    def test_refuses_to_overwrite_existing_plan(self):
        tests = self.root / "tests"
        tests.mkdir()
        (tests / OUTPUT_NAME).write_text("{}\n", encoding="utf-8")
        with self.assertRaises(AcceptanceTestPlanError):
            generate_acceptance_test_plan(
                component_dir=self.root,
                request=self.request,
                specification=self.specification,
            )

    def test_rejects_malformed_acceptance_criterion(self):
        bad = {
            **self.specification,
            "requirements": {"acceptance": [{"criterion_id": "AC-001", "statement": ""}]},
        }
        with self.assertRaises(AcceptanceTestPlanError):
            generate_acceptance_test_plan(
                component_dir=self.root,
                request=self.request,
                specification=bad,
            )


if __name__ == "__main__":
    unittest.main()
