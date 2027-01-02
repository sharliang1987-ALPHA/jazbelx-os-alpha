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

from alpha_generation_manifest import (
    MANIFEST_NAME,
    GenerationManifestError,
    create_generation_manifest,
)


class GenerationManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "component"
        (self.root / "src").mkdir(parents=True)
        self.interface_path = self.root / "src" / "alpha_interface.rs"
        self.interface_path.write_text("pub trait Example {}\n", encoding="utf-8")
        self.request = {
            "request_sha256": "a" * 64,
            "component": {"component_id": "org.alpha.example"},
        }
        self.specification = {
            "specification_sha256": "b" * 64,
            "source_request_sha256": "a" * 64,
            "requirements": {
                "functional": [{"requirement_id": "FR-001"}],
                "acceptance": [{"criterion_id": "AC-001", "statement": "The component satisfies the declared acceptance criterion."}],
            },
        }
        self.interface_result = {
            "status": "GENERATED_DECLARATIONS",
            "generated_file": str(self.interface_path),
            "source_sha256": hashlib.sha256(self.interface_path.read_bytes()).hexdigest(),
        }
        tests_dir = self.root / "tests"
        tests_dir.mkdir()
        self.test_plan_path = tests_dir / "alpha_acceptance_test_plan.json"
        self.test_plan_path.write_text('{"cases":[{"test_case_id":"AT-001"}]}\\n', encoding="utf-8")
        self.test_plan_result = {
            "status": "GENERATED_ACCEPTANCE_TEST_PLAN",
            "generated_file": str(self.test_plan_path),
            "source_sha256": hashlib.sha256(self.test_plan_path.read_bytes()).hexdigest(),
            "case_count": 1,
            "executable_tests_generated": False,
            "tests_executed": False,
            "coverage_established": False,
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_manifest_records_actual_hash_and_traceability_without_claiming_coverage(self):
        result = create_generation_manifest(
            component_dir=self.root,
            request=self.request,
            specification=self.specification,
            interface_result=self.interface_result,
            test_plan_result=self.test_plan_result,
        )
        artifact = result["artifacts"][0]
        self.assertEqual(artifact["path"], "src/alpha_interface.rs")
        self.assertEqual(artifact["sha256"], self.interface_result["source_sha256"])
        self.assertEqual(artifact["input_reference"], "request.interface")
        self.assertEqual(result["artifacts"][1]["path"], "tests/alpha_acceptance_test_plan.json")
        self.assertEqual(result["artifacts"][1]["input_reference"], "request.requirements.acceptance_criteria")
        self.assertFalse(result["traceability"]["semantic_coverage_claimed"])
        self.assertFalse(result["traceability"]["acceptance_criteria"][0]["test_mapping_established"])
        obligations = result["traceability"]["test_obligations"]
        self.assertEqual(len(obligations), 1)
        self.assertEqual(obligations[0]["obligation_id"], "TEST-OBL-001")
        self.assertEqual(obligations[0]["criterion_id"], "AC-001")
        self.assertEqual(obligations[0]["implementation_status"], "design_plan_created")
        self.assertEqual(obligations[0]["test_plan_file"], "tests/alpha_acceptance_test_plan.json")
        self.assertEqual(obligations[0]["test_case_id"], "AT-001")
        self.assertFalse(obligations[0]["executable_test_created"])
        self.assertFalse(obligations[0]["test_execution_performed"])
        self.assertFalse(obligations[0]["coverage_established"])
        self.assertFalse(result["validation"]["source_compiled"])
        self.assertFalse(result["validation"]["build_execution_permitted"])
        persisted = json.loads((self.root / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(persisted, result)

    def test_rejects_generator_digest_mismatch(self):
        bad = dict(self.interface_result, source_sha256="c" * 64)
        with self.assertRaises(GenerationManifestError):
            create_generation_manifest(
                component_dir=self.root,
                request=self.request,
                specification=self.specification,
                interface_result=bad,
            )

    def test_rejects_artifact_outside_component(self):
        outside = Path(self.temp.name) / "outside.rs"
        outside.write_text("outside\n", encoding="utf-8")
        bad = dict(
            self.interface_result,
            generated_file=str(outside),
            source_sha256=hashlib.sha256(outside.read_bytes()).hexdigest(),
        )
        with self.assertRaises(GenerationManifestError):
            create_generation_manifest(
                component_dir=self.root,
                request=self.request,
                specification=self.specification,
                interface_result=bad,
            )

    def test_rejects_symlink_artifact(self):
        link = self.root / "src" / "alpha_interface.rs"
        link.unlink()
        target = self.root / "src" / "real.rs"
        target.write_text("pub trait Example {}\n", encoding="utf-8")
        link.symlink_to(target.name)
        bad = dict(
            self.interface_result,
            source_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        )
        with self.assertRaises(GenerationManifestError):
            create_generation_manifest(
                component_dir=self.root,
                request=self.request,
                specification=self.specification,
                interface_result=bad,
            )


if __name__ == "__main__":
    unittest.main()
