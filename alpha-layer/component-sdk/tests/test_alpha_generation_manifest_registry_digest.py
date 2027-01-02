from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_component_registry import _tree_digest


class GenerationManifestRegistryDigestTests(unittest.TestCase):
    def test_generation_manifest_is_part_of_registered_tree_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "component"
            (root / "src").mkdir(parents=True)
            (root / "src" / "lib.rs").write_text("pub fn alpha() {}\n", encoding="utf-8")
            manifest = root / "alpha-generation-manifest.json"
            manifest.write_text('{"manifest_sha256":"' + "a" * 64 + '"}\n', encoding="utf-8")

            tests_dir = root / "tests"
            tests_dir.mkdir()
            test_plan = tests_dir / "alpha_acceptance_test_plan.json"
            test_plan.write_text('{"plan_sha256":"' + "c" * 64 + '"}\\n', encoding="utf-8")

            first_digest, first_count, first_bytes = _tree_digest(root)
            self.assertEqual(first_count, 3)
            self.assertGreater(first_bytes, 0)

            manifest.write_text('{"manifest_sha256":"' + "b" * 64 + '"}\n', encoding="utf-8")
            second_digest, second_count, second_bytes = _tree_digest(root)

            self.assertEqual(second_count, 3)
            self.assertEqual(second_bytes, first_bytes)
            self.assertNotEqual(second_digest, first_digest)

            test_plan.write_text('{"plan_sha256":"' + "d" * 64 + '"}\\n', encoding="utf-8")
            third_digest, third_count, third_bytes = _tree_digest(root)
            self.assertEqual(third_count, 3)
            self.assertEqual(third_bytes, second_bytes)
            self.assertNotEqual(third_digest, second_digest)


if __name__ == "__main__":
    unittest.main()
