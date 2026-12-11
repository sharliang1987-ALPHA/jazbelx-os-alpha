import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
PLANNER_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-compatibility-planner.py"
ORCHESTRATOR_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-installation-orchestrator.py"

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

PLANNER = load("alpha_planner_for_install_test", PLANNER_PATH)
MOD = load("alpha_installation_orchestrator", ORCHESTRATOR_PATH)
GIB = 1024 ** 3

def hardware_plan(ram=8 * GIB, arch="x86_64"):
    inventory = {
        "schema_version": 2,
        "system": {"architecture": arch},
        "cpu": {"model": "Test CPU", "logical_cpus": 4, "supports_64bit": True},
        "memory": {"total_bytes": ram, "available_bytes": ram // 2, "swap_total_bytes": 0},
        "firmware": {"boot_mode": "uefi", "secure_boot_status": "requires_verification"},
        "pci_devices": [{"type": "display", "driver": "i915"}, {"type": "network", "driver": "e1000"}],
        "storage": [{"name": "sda", "size_bytes": 64 * GIB}],
        "network": [{"name": "eth0"}],
        "peripherals": {"sound": [{"name": "card0"}], "drm": [{"name": "card0-HDMI-A-1"}],
                        "usb": [{"name": "1-1"}], "bluetooth": [], "input": [{"name": "event0"}]},
        "thermal_power": {"thermal_zones": [{"name": "thermal_zone0"}], "power_supplies": []},
    }
    return {"plan": PLANNER.plan(inventory)}

class InstallationOrchestratorTests(unittest.TestCase):
    def test_builds_ordered_dry_run_transaction(self):
        result = MOD.build_transaction(hardware_plan())
        self.assertEqual(result["plan_mode"], "dry-run-only")
        self.assertEqual(result["readiness"], "preflight-passed-installation-not-implemented")
        self.assertEqual([step["sequence"] for step in result["steps"]], list(range(1, 12)))
        self.assertEqual(result["steps"][0]["id"], "hardware_preflight")
        self.assertEqual(result["steps"][-1]["id"], "first_boot")

    def test_never_performs_disk_or_bootloader_operations(self):
        result = MOD.build_transaction(hardware_plan(), target_device="/dev/sda")
        self.assertEqual(result["target"]["device_identifier"], "/dev/sda")
        self.assertFalse(result["target"]["disk_access_performed"])
        for key in ("disk_writes", "partition_changes", "filesystem_formatting",
                    "rootfs_copy", "bootloader_changes", "driver_installation"):
            self.assertFalse(result["safety"][key])
        self.assertTrue(all(step["execution"] == "not-implemented" for step in result["steps"]))

    def test_target_is_informational_and_not_selected_or_confirmed(self):
        result = MOD.build_transaction(hardware_plan(), target_device="Disk 1 · 256 GB")
        self.assertFalse(result["target"]["selected"])
        self.assertFalse(result["target"]["confirmed"])

    def test_unsupported_architecture_is_blocked(self):
        result = MOD.build_transaction(hardware_plan(arch="aarch64"))
        self.assertEqual(result["readiness"], "blocked-unsupported-architecture")
        self.assertTrue(result["blockers"])

    def test_recovery_only_profile_is_blocked_from_standard_install(self):
        result = MOD.build_transaction(hardware_plan(ram=GIB))
        self.assertEqual(result["readiness"], "blocked-minimum-resource-profile")

    def test_rejects_invalid_hardware_plan(self):
        with self.assertRaises(MOD.PlanError):
            MOD.build_transaction({"product": "other"})

    def test_rejects_invalid_target_label(self):
        with self.assertRaises(MOD.PlanError):
            MOD.build_transaction(hardware_plan(), target_device="  ")

    def test_required_confirmations_are_separate(self):
        result = MOD.build_transaction(hardware_plan())
        self.assertEqual(len(result["required_independent_confirmations"]), 3)
        self.assertIn("disco destino", result["required_independent_confirmations"][2])

if __name__ == "__main__":
    unittest.main()
