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
        "schema_version": 2,
        "system": {"architecture": arch},
        "cpu": {"model": "Test CPU", "logical_cpus": cores, "supports_64bit": True},
        "memory": {"total_bytes": ram, "available_bytes": ram // 2, "swap_total_bytes": 0},
        "firmware": {"boot_mode": "uefi", "secure_boot_status": "requires_verification"},
        "pci_devices": [{"type": "display", "driver": display_driver}, {"type": "network", "driver": "e1000"}],
        "storage": [{"name": "sda", "size_bytes": 64 * GIB}],
        "network": [{"name": "eth0"}],
        "peripherals": {"sound": [{"name": "card0"}], "drm": [{"name": "card0-HDMI-A-1"}],
                        "usb": [{"name": "1-1"}], "bluetooth": [], "input": [{"name": "event0"}]},
        "thermal_power": {"thermal_zones": [{"name": "thermal_zone0"}], "power_supplies": []},
    }


class CompatibilityPlannerTests(unittest.TestCase):
    def test_legacy_resources_select_lightweight_profile(self):
        result = MOD.plan(inventory(3 * GIB, cores=2))
        self.assertEqual(result["profile"], "legacy")
        self.assertEqual(result["desktop_mode"], "lightweight")
        self.assertEqual(result["feature_policy"]["animations"], "disabled")

    def test_standard_resources_select_standard_profile(self):
        self.assertEqual(MOD.plan(inventory(6 * GIB, cores=4))["profile"], "standard")

    def test_high_resources_select_performance_profile(self):
        self.assertEqual(MOD.plan(inventory(16 * GIB, cores=8))["profile"], "performance")

    def test_low_memory_selects_recovery_only(self):
        self.assertEqual(MOD.plan(inventory(GIB))["profile"], "recovery-only")

    def test_non_x86_architecture_requires_separate_port(self):
        self.assertEqual(MOD.plan(inventory(8 * GIB, arch="aarch64"))["profile"], "unsupported-by-this-image")

    def test_missing_gpu_driver_disables_effects_until_validation(self):
        result = MOD.plan(inventory(8 * GIB, cores=4, display_driver=None))
        self.assertTrue(any("sin controlador" in warning for warning in result["warnings"]))
        self.assertEqual(result["feature_policy"]["desktop_effects"], "disabled-until-driver-validation")
        self.assertEqual(result["decision_scope"], "recommendation-only")

    def test_installer_plan_assesses_each_hardware_domain(self):
        result = MOD.plan(inventory(8 * GIB, cores=4))
        self.assertEqual(result["phase"], "installer-preflight")
        for name in ("cpu", "memory", "graphics", "storage", "network", "audio",
                     "usb_bluetooth_input", "firmware", "thermal_power"):
            self.assertIn(name, result["hardware_assessment"])
        self.assertTrue(result["safety"]["read_only"])
        self.assertFalse(result["safety"]["automatic_partitioning"])

    def test_unknown_components_are_verification_not_incompatibility(self):
        data = {"system": {"architecture": "x86_64"}, "cpu": {}, "memory": {},
                "pci_devices": [], "storage": [], "network": [],
                "peripherals": {}, "firmware": {}, "thermal_power": {}}
        result = MOD.plan(data)
        self.assertEqual(result["hardware_assessment"]["graphics"]["status"], "requires-verification")
        self.assertEqual(result["hardware_assessment"]["memory"]["status"], "requires-verification")
        self.assertNotEqual(result["profile"], "unsupported-by-this-image")

    def test_no_detected_network_does_not_block_offline_installation(self):
        data = inventory(8 * GIB, cores=4)
        data["network"] = []
        data["pci_devices"] = [d for d in data["pci_devices"] if d["type"] != "network"]
        result = MOD.plan(data)
        self.assertTrue(any("No se detectó conectividad" in warning for warning in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
