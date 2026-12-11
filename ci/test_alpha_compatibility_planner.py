import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-compatibility-planner.py"
SPEC = importlib.util.spec_from_file_location("alpha_compatibility_planner", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)
GIB = 1024 ** 3


def inventory(ram, cores=2, arch="x86_64", display_driver="i915"):
    return {
        "system": {"architecture": arch},
        "cpu": {"logical_cpus": cores},
        "memory": {"total_bytes": ram},
        "pci_devices": [{"type": "display", "driver": display_driver}],
    }


class CompatibilityPlannerTests(unittest.TestCase):
    def test_legacy_resources_select_lightweight_profile(self):
        result = MOD.plan(inventory(3 * GIB, cores=2))
        self.assertEqual(result["profile"], "legacy")
        self.assertEqual(result["desktop_mode"], "lightweight")
        self.assertFalse(result["service_policy"]["animations"])

    def test_standard_resources_select_standard_profile(self):
        self.assertEqual(MOD.plan(inventory(6 * GIB, cores=4))["profile"], "standard")

    def test_high_resources_select_performance_profile(self):
        self.assertEqual(MOD.plan(inventory(16 * GIB, cores=8))["profile"], "performance")

    def test_low_memory_selects_recovery_only(self):
        self.assertEqual(MOD.plan(inventory(GIB))["profile"], "recovery-only")

    def test_non_x86_architecture_requires_separate_port(self):
        self.assertEqual(MOD.plan(inventory(8 * GIB, arch="aarch64"))["profile"], "unsupported-by-this-image")

    def test_missing_gpu_driver_adds_warning_without_installing(self):
        result = MOD.plan(inventory(8 * GIB, cores=4, display_driver=None))
        self.assertTrue(any("sin controlador" in warning for warning in result["warnings"]))
        self.assertEqual(result["decision_scope"], "recommendation-only")


if __name__ == "__main__":
    unittest.main()
