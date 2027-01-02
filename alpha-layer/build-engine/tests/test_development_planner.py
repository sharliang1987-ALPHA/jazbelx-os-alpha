from pathlib import Path
import unittest

from alpha_build_engine.capability_catalog import load_capability_catalog
from alpha_build_engine.development_planner import (
    DevelopmentPlanError,
    create_development_plan,
)


ROOT = Path(__file__).parents[1]


class DevelopmentPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_capability_catalog(ROOT / "development-capabilities.toml")

    def test_rust_plan_is_dependency_ordered_and_non_executable(self):
        request = {
            "request_sha256": "a" * 64,
            "component": {"language": "rust"},
        }
        plan = create_development_plan(
            request, self.catalog, {"toolchain_count": 0}
        )
        self.assertEqual(plan["capability_order"], ["linker.native", "rust"])
        self.assertFalse(plan["decisions"]["compiler_invoked"])
        self.assertFalse(plan["decisions"]["build_execution_permitted"])
        self.assertEqual(plan["inventory"]["registry_toolchain_count"], 0)
        self.assertFalse(plan["inventory"]["availability_inferred"])

    def test_rejects_unsupported_language(self):
        request = {"component": {"language": "java"}}
        with self.assertRaises(DevelopmentPlanError):
            create_development_plan(request, self.catalog)

    def test_rejects_missing_component(self):
        with self.assertRaises(DevelopmentPlanError):
            create_development_plan({}, self.catalog)

    def test_rejects_invalid_inventory_count(self):
        request = {"component": {"language": "rust"}}
        with self.assertRaises(DevelopmentPlanError):
            create_development_plan(
                request, self.catalog, {"toolchain_count": True}
            )

    def test_rejects_unknown_dependency(self):
        catalog = dict(self.catalog)
        catalog["capabilities"] = [
            dict(item, requires=["not-declared"]) if item["id"] == "rust" else item
            for item in self.catalog["capabilities"]
        ]
        request = {"component": {"language": "rust"}}
        with self.assertRaises(DevelopmentPlanError):
            create_development_plan(request, catalog)

    def test_rejects_dependency_cycle(self):
        catalog = dict(self.catalog)
        catalog["capabilities"] = [
            dict(item, requires=["rust"]) if item["id"] == "linker.native" else item
            for item in self.catalog["capabilities"]
        ]
        request = {"component": {"language": "rust"}}
        with self.assertRaises(DevelopmentPlanError):
            create_development_plan(request, catalog)


if __name__ == "__main__":
    unittest.main()
