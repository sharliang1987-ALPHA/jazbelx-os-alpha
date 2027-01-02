from pathlib import Path
import tempfile
import unittest

from alpha_build_engine.capability_catalog import (
    CapabilityCatalogError,
    load_capability_catalog,
)


CATALOG = Path(__file__).parents[1] / "development-capabilities.toml"


class CapabilityCatalogTests(unittest.TestCase):
    def test_repository_catalog_is_valid_and_non_executable(self):
        catalog = load_capability_catalog(CATALOG)
        self.assertEqual(catalog["schema_version"], 1)
        self.assertGreaterEqual(len(catalog["capabilities"]), 1)
        self.assertFalse(catalog["execution_permitted"])
        self.assertFalse(catalog["policy"]["compiler_execution"])

    def test_rejects_unknown_top_level_field(self):
        source = CATALOG.read_text(encoding="utf-8") + "\nunexpected = true\n"
        self._assert_invalid(source)

    def test_rejects_duplicate_capability_id(self):
        source = CATALOG.read_text(encoding="utf-8")
        source = source.replace('id = "cpp"', 'id = "c"', 1)
        self._assert_invalid(source)

    def test_rejects_unknown_dependency(self):
        source = CATALOG.read_text(encoding="utf-8")
        original = 'requires = ["assembly", "linker.native"]'
        self.assertIn(original, source)
        source = source.replace(original, 'requires = ["missing.capability"]', 1)
        self._assert_invalid(source)

    def test_rejects_duplicate_roles(self):
        source = CATALOG.read_text(encoding="utf-8")
        source = source.replace('roles = ["compiler", "package_manager", "test_runner"]',
                                'roles = ["compiler", "compiler"]', 1)
        self._assert_invalid(source)

    def test_rejects_execution_enablement(self):
        source = CATALOG.read_text(encoding="utf-8")
        source = source.replace("execution_permitted = false", "execution_permitted = true", 1)
        self._assert_invalid(source)

    def test_rejects_policy_drift(self):
        source = CATALOG.read_text(encoding="utf-8")
        source = source.replace("compiler_execution = false", "compiler_execution = true", 1)
        self._assert_invalid(source)

    def _assert_invalid(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.toml"
            path.write_text(source, encoding="utf-8")
            with self.assertRaises(CapabilityCatalogError):
                load_capability_catalog(path)


if __name__ == "__main__":
    unittest.main()
