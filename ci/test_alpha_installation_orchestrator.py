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
        self.assertEqual(result["readiness"], "blocked-existing-os-protection-unavailable")
        self.assertEqual([step["sequence"] for step in result["steps"]], list(range(1, 13)))
        self.assertEqual(result["steps"][0]["id"], "hardware_preflight")
        self.assertEqual(result["steps"][3]["id"], "existing_os_protection")
        self.assertEqual(result["steps"][-1]["id"], "first_boot")
        self.assertEqual(result["steps"][3]["status"], "blocked-inventory-or-inspection-missing")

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


    def test_missing_target_inventory_is_an_explicit_blocker(self):
        result = MOD.build_transaction(hardware_plan())
        self.assertIsNone(result["existing_os_protection"])
        self.assertIn("Falta el inventario de destinos", result["existing_os_protection_error"])
        self.assertTrue(any("Falta el inventario" in item for item in result["blockers"]))

    def test_existing_windows_is_detected_before_target_selection(self):
        target_inventory = {
            "phase": "installer-target-inventory",
            "disks": [{
                "name": "sdb",
                "device_path": "/dev/sdb",
                "partitions": [{
                    "device_path": "/dev/sdb1",
                    "mounts": [{
                        "mountpoint": "/mnt/windows",
                        "read_only": True,
                        "mount_role": "manually-mounted-volume",
                    }],
                }],
            }],
        }
        result = MOD.build_transaction(
            hardware_plan(),
            target_inventory=target_inventory,
            inspections={"/mnt/windows": {
                "status": "identified-windows",
                "operating_system": "windows",
                "confidence": "high",
            }},
        )
        self.assertEqual(result["steps"][3]["id"], "existing_os_protection")
        self.assertEqual(result["existing_os_protection"]["disks"][0]["state"],
                         "existing-operating-system-detected")
        self.assertTrue(result["existing_os_protection"]["disks"][0]["installation_blocked"])
        self.assertFalse(result["target"]["selected"])
        self.assertFalse(result["target"]["disk_access_performed"])

    def test_unmounted_target_inventory_remains_unknown_and_blocked(self):
        target_inventory = {
            "phase": "installer-target-inventory",
            "disks": [{
                "name": "sdb",
                "device_path": "/dev/sdb",
                "partitions": [{"device_path": "/dev/sdb1", "mounts": []}],
            }],
        }
        result = MOD.build_transaction(hardware_plan(), target_inventory=target_inventory)
        disk = result["existing_os_protection"]["disks"][0]
        self.assertEqual(disk["state"], "operating-system-not-verified")
        self.assertTrue(disk["installation_blocked"])
        self.assertFalse(disk["blank_disk_claim_allowed"])

    def test_existing_windows_blocks_readiness(self):
        target_inventory = {
            "phase": "installer-target-inventory",
            "disks": [{
                "name": "sdb", "device_path": "/dev/sdb",
                "partitions": [{
                    "device_path": "/dev/sdb1",
                    "mounts": [{"mountpoint": "/mnt/windows", "read_only": True,
                                "mount_role": "manually-mounted-volume"}],
                }],
            }],
        }
        result = MOD.build_transaction(
            hardware_plan(), target_inventory=target_inventory,
            inspections={"/mnt/windows": {"status": "identified-windows",
                                          "operating_system": "windows", "confidence": "high"}},
        )
        self.assertEqual(result["readiness"], "blocked-existing-os-review-required")
        self.assertFalse(result["target"]["selected"])

    def test_unmounted_partition_blocks_readiness_as_unknown(self):
        target_inventory = {
            "phase": "installer-target-inventory",
            "disks": [{"name": "sdb", "device_path": "/dev/sdb",
                       "partitions": [{"device_path": "/dev/sdb1", "mounts": []}]}],
        }
        result = MOD.build_transaction(hardware_plan(), target_inventory=target_inventory)
        self.assertEqual(result["readiness"], "blocked-existing-os-review-required")
        self.assertEqual(result["existing_os_protection"]["disks"][0]["state"],
                         "operating-system-not-verified")

    def test_empty_disk_list_fails_closed(self):
        target_inventory = {"phase": "installer-target-inventory", "disks": []}
        result = MOD.build_transaction(hardware_plan(), target_inventory=target_inventory)
        self.assertEqual(result["readiness"], "blocked-no-verifiable-installation-targets")

    def test_invalid_target_inventory_is_not_silently_accepted(self):
        result = MOD.build_transaction(hardware_plan(), target_inventory={"phase": "wrong"})
        self.assertIsNone(result["existing_os_protection"])
        self.assertIn("No se pudo validar", result["existing_os_protection_error"])

    def test_target_selector_review_is_included_without_selecting_disk(self):
        target_inventory = {
            "phase": "installer-target-inventory",
            "disks": [{
                "name": "sdb", "device_path": "/dev/sdb",
                "stable_ids": ["wwn-TEST-001"], "serial": "SERIAL-001",
                "size_bytes": 128000000000, "model": "Target SSD", "vendor": "TestVendor",
                "selectable": True, "blocked_reasons": [], "is_live_media": False,
                "mounted": False, "swap_active": False, "read_only": False,
                "topology": {"holders": [], "slaves": []},
                "partitions": [{"device_path": "/dev/sdb1", "mounted": False, "swap_active": False}],
            }],
        }
        inspections = {"/mnt/data": {"status": "unrecognized"}}
        target_inventory["disks"][0]["partitions"][0]["mounts"] = [{
            "mountpoint": "/mnt/data", "read_only": True, "mount_role": "manually-mounted-volume"
        }]
        result = MOD.build_transaction(hardware_plan(), target_inventory=target_inventory,
                                        inspections=inspections)
        self.assertIsNotNone(result["target_selection_review"])
        self.assertFalse(result["target"]["selected"])
        self.assertFalse(result["target_selection_review"]["safety"]["installation_authorized"])

    def test_target_selector_error_is_a_readiness_blocker(self):
        target_inventory = {"phase": "installer-target-inventory", "disks": []}
        result = MOD.build_transaction(hardware_plan(), target_inventory=target_inventory)
        self.assertEqual(result["readiness"], "blocked-no-verifiable-installation-targets")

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
