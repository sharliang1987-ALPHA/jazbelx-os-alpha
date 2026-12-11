import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-target-selector.py"
spec = importlib.util.spec_from_file_location("alpha_target_selector", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


def inventory():
    return {
        "phase": "installer-target-inventory",
        "disks": [{
            "name": "sdb", "device_path": "/dev/sdb",
            "stable_ids": ["wwn-TEST-001", "ata-TEST-001"],
            "serial": "SERIAL-001", "size_bytes": 128000000000,
            "model": "Target SSD", "vendor": "TestVendor",
            "selectable": True, "blocked_reasons": [],
            "is_live_media": False, "mounted": False, "swap_active": False,
            "read_only": False, "topology": {"holders": [], "slaves": []},
            "partitions": [{
                "device_path": "/dev/sdb1", "mounted": False, "swap_active": False,
            }],
        }],
    }


def protection(state="no-known-os-markers-in-inspected-volumes", unknowns=None):
    return {
        "disks": [{
            "disk": "/dev/sdb", "state": state, "unknowns": unknowns or [],
            "installation_blocked": True,
        }],
        "safety": {"installation_authorized": False},
    }


class TargetSelectorTests(unittest.TestCase):
    def test_clean_candidate_still_requires_independent_confirmation(self):
        result = MOD.evaluate(inventory(), protection())
        candidate = result["candidates"][0]
        self.assertTrue(candidate["eligible_for_manual_selection"])
        self.assertEqual(candidate["status"], "candidate-requires-independent-confirmation")
        self.assertFalse(candidate["automatic_selection_allowed"])
        self.assertFalse(candidate["installation_authorized"])
        self.assertEqual(len(candidate["identity_fingerprint"]), 64)

    def test_existing_windows_blocks_candidate(self):
        result = MOD.evaluate(inventory(), protection("existing-operating-system-detected"))
        self.assertFalse(result["candidates"][0]["eligible_for_manual_selection"])

    def test_unknown_partition_blocks_candidate(self):
        result = MOD.evaluate(inventory(), protection("operating-system-not-verified",
                                                       ["sdb1 no inspeccionada"]))
        self.assertFalse(result["candidates"][0]["eligible_for_manual_selection"])

    def test_missing_persistent_identity_blocks_candidate(self):
        data = inventory()
        data["disks"][0]["stable_ids"] = []
        result = MOD.evaluate(data, protection())
        self.assertFalse(result["candidates"][0]["eligible_for_manual_selection"])

    def test_duplicate_identity_blocks_all_affected_candidates(self):
        data = inventory()
        duplicate = dict(data["disks"][0])
        duplicate["device_path"] = "/dev/sdc"
        data["disks"].append(duplicate)
        result = MOD.evaluate(data, protection())
        self.assertTrue(all(not item["eligible_for_manual_selection"] for item in result["candidates"]))

    def test_live_or_mounted_disk_is_blocked(self):
        data = inventory()
        data["disks"][0]["is_live_media"] = True
        result = MOD.evaluate(data, protection())
        self.assertFalse(result["candidates"][0]["eligible_for_manual_selection"])

    def test_invalid_inventory_is_rejected(self):
        with self.assertRaises(MOD.SelectionError):
            MOD.evaluate({"phase": "wrong", "disks": []}, protection())


if __name__ == "__main__":
    unittest.main()
