import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-target-confirmation.py"
spec = importlib.util.spec_from_file_location("alpha_target_confirmation", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


def inputs():
    disk = {
        "name": "sdb", "device_path": "/dev/sdb",
        "stable_ids": ["wwn-TEST-001"], "serial": "SERIAL-001",
        "size_bytes": 128000000000, "model": "Target SSD", "vendor": "TestVendor",
        "selectable": True, "blocked_reasons": [], "is_live_media": False,
        "mounted": False, "swap_active": False, "read_only": False,
        "topology": {"holders": [], "slaves": []},
        "partitions": [{"device_path": "/dev/sdb1", "mounted": False, "swap_active": False}],
    }
    inventory = {"phase": "installer-target-inventory", "disks": [disk]}
    protection = {
        "disks": [{
            "disk": "/dev/sdb", "state": "no-known-os-markers-in-inspected-volumes",
            "unknowns": [], "installation_blocked": True,
        }],
        "safety": {"installation_authorized": False},
    }
    review = MOD.load_selector().evaluate(inventory, protection)
    candidate = review["candidates"][0]
    selection = {
        "phase": "installer-target-selection-preflight",
        "selected_device_path": candidate["device_path"],
        "selected_persistent_identity": candidate["persistent_identity"],
        "selected_identity_fingerprint": candidate["identity_fingerprint"],
    }
    confirmation = {
        "confirm_selected_target": True,
        "typed_persistent_identity": "wwn-TEST-001",
    }
    return inventory, protection, selection, confirmation


class TargetConfirmationTests(unittest.TestCase):
    def test_confirms_only_plan_target_after_fresh_revalidation(self):
        result = MOD.confirm(*inputs())
        self.assertEqual(result["confirmation_status"], "target-confirmed-for-installation-plan-only")
        self.assertTrue(result["fresh_revalidation"]["identity_and_fingerprint_match"])
        self.assertTrue(result["safety"]["target_selected_for_plan"])
        self.assertFalse(result["safety"]["installation_authorized"])
        self.assertFalse(result["safety"]["execution_allowed"])
        self.assertTrue(result["safety"]["final_destructive_confirmation_required"])

    def test_rejects_missing_explicit_confirmation(self):
        args = list(inputs())
        args[3]["confirm_selected_target"] = False
        with self.assertRaises(MOD.ConfirmationError):
            MOD.confirm(*args)

    def test_rejects_wrong_typed_identity(self):
        args = list(inputs())
        args[3]["typed_persistent_identity"] = "wrong"
        with self.assertRaises(MOD.ConfirmationError):
            MOD.confirm(*args)

    def test_rejects_changed_capacity_or_model_fingerprint(self):
        args = list(inputs())
        args[0]["disks"][0]["size_bytes"] += 1
        with self.assertRaises(MOD.ConfirmationError):
            MOD.confirm(*args)

    def test_rejects_device_that_becomes_mounted(self):
        args = list(inputs())
        args[0]["disks"][0]["mounted"] = True
        args[0]["disks"][0]["selectable"] = False
        args[0]["disks"][0]["blocked_reasons"] = ["Mounted"]
        with self.assertRaises(MOD.ConfirmationError):
            MOD.confirm(*args)

    def test_rejects_changed_persistent_identity(self):
        args = list(inputs())
        args[0]["disks"][0]["stable_ids"] = ["wwn-OTHER"]
        with self.assertRaises(MOD.ConfirmationError):
            MOD.confirm(*args)


if __name__ == "__main__":
    unittest.main()
