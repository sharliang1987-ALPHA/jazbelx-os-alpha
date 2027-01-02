from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from alpha_build_engine.toolchain_inventory import inspect_toolchains


class ToolchainInventoryTests(unittest.TestCase):
    def test_empty_registry_reports_no_toolchains_and_no_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "toolchains.toml"
            path.write_text("schema_version = 1\n\n[toolchains]\n", encoding="utf-8")
            result = inspect_toolchains(path)
        self.assertEqual(result["registry_status"], "valid")
        self.assertEqual(result["toolchain_count"], 0)
        self.assertEqual(result["toolchains"], [])
        self.assertFalse(result["compiler_execution_performed"])
        self.assertFalse(result["build_execution_permitted"])

    def test_invalid_registry_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "toolchains.toml"
            path.write_text("not valid = [", encoding="utf-8")
            result = inspect_toolchains(path)
        self.assertEqual(result["registry_status"], "invalid_or_unavailable")
        self.assertFalse(result["compiler_execution_performed"])
        self.assertFalse(result["build_execution_permitted"])


if __name__ == "__main__":
    unittest.main()
