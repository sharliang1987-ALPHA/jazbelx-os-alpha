import importlib.util
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-existing-os-protection.py"
SPEC = importlib.util.spec_from_file_location("alpha_existing_os_protection", MODULE)
PROTECTION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROTECTION)


def inventory(*partitions):
    return {
        "phase": "installer-target-inventory",
        "disks": [{
            "name": "sdb",
            "device_path": "/dev/sdb",
            "partitions": list(partitions),
        }],
    }


def partition(path="/dev/sdb1", mounts=None):
    return {"device_path": path, "mounts": mounts or []}


def mount(path="/mnt/inspect"):
    return {
        "mountpoint": path,
        "read_only": True,
        "mount_role": "manually-mounted-volume",
    }


def inspection(status, os_name="not-determined", confidence="none"):
    return {
        "status": status,
        "operating_system": os_name,
        "confidence": confidence,
    }


class ExistingOSProtectionTests(unittest.TestCase):
    def test_identified_windows_blocks_disk(self):
        result = PROTECTION.evaluate(
            inventory(partition(mounts=[mount()])),
            {"/mnt/inspect": inspection("identified-windows", "windows", "high")},
        )["disks"][0]
        self.assertEqual(result["state"], "existing-operating-system-detected")
        self.assertTrue(result["installation_blocked"])
        self.assertFalse(result["automatic_selection_allowed"])

    def test_identified_linux_blocks_disk(self):
        result = PROTECTION.evaluate(
            inventory(partition(mounts=[mount()])),
            {"/mnt/inspect": inspection("identified-linux", "linux", "high")},
        )["disks"][0]
        self.assertEqual(result["state"], "existing-operating-system-detected")

    def test_partial_windows_evidence_is_not_misclassified_as_confirmed(self):
        result = PROTECTION.evaluate(
            inventory(partition(mounts=[mount()])),
            {"/mnt/inspect": inspection("possible-windows-incomplete-evidence")},
        )["disks"][0]
        self.assertEqual(result["state"], "possible-existing-operating-system")
        self.assertTrue(result["installation_blocked"])

    def test_unmounted_partition_remains_unknown_not_blank(self):
        result = PROTECTION.evaluate(inventory(partition()), {})["disks"][0]
        self.assertEqual(result["state"], "operating-system-not-verified")
        self.assertFalse(result["blank_disk_claim_allowed"])
        self.assertIn("no se considera vacía", " ".join(PROTECTION.evaluate(
            inventory(partition()), {}
        )["limitations"]))

    def test_unrecognized_read_only_volume_does_not_authorize_installation(self):
        result = PROTECTION.evaluate(
            inventory(partition(mounts=[mount()])),
            {"/mnt/inspect": inspection("unrecognized")},
        )["disks"][0]
        self.assertEqual(result["state"], "no-known-os-markers-in-inspected-volumes")
        self.assertTrue(result["installation_blocked"])
        self.assertFalse(result["blank_disk_claim_allowed"])

    def test_active_root_or_live_mount_is_not_accepted_as_inspection(self):
        active = mount("/")
        active["mount_role"] = "root-filesystem-mount"
        result = PROTECTION.evaluate(
            inventory(partition(mounts=[active])),
            {"/": inspection("identified-linux", "linux", "high")},
        )["disks"][0]
        self.assertEqual(result["state"], "operating-system-not-verified")
        self.assertEqual(result["findings"], [])

    def test_multiple_partitions_group_under_same_parent_disk(self):
        result = PROTECTION.evaluate(
            inventory(
                partition("/dev/sdb1", [mount("/mnt/one")]),
                partition("/dev/sdb2", [mount("/mnt/two")]),
            ),
            {
                "/mnt/one": inspection("identified-linux", "linux", "high"),
                "/mnt/two": inspection("possible-windows-incomplete-evidence"),
            },
        )["disks"][0]
        self.assertEqual(result["disk"], "/dev/sdb")
        self.assertEqual(len(result["findings"]), 2)
        self.assertEqual(result["state"], "existing-operating-system-detected")

    def test_never_claims_blank_disk_or_allows_automatic_selection(self):
        result = PROTECTION.evaluate(inventory(partition()), {}) 
        self.assertFalse(result["safety"]["absence_of_markers_means_blank_disk"])
        for disk in result["disks"]:
            self.assertFalse(disk["automatic_selection_allowed"])
            self.assertTrue(disk["installation_blocked"])


if __name__ == "__main__":
    unittest.main()
