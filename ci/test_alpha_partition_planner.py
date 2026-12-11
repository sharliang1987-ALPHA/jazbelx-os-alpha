import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-partition-planner.py"
spec = importlib.util.spec_from_file_location("alpha_partition_planner", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


def fixture(firmware="uefi", mode="alongside-existing-os"):
    disk = {
        "eligible_for_manual_selection": True,
        "device_path": "/dev/nvme0n1",
        "identity_fingerprint": "a" * 64,
        "size_bytes": 256 * MOD.GIB,
    }
    partition_map = {
        "verified": True,
        "disk_identity_fingerprint": "a" * 64,
        "table_type": "gpt",
        "partitions": [{
            "role": "windows-system", "operating_system": "identified-windows",
            "verified": True, "start_bytes": 1 * MOD.GIB, "size_bytes": 90 * MOD.GIB,
        }],
        "verified_free_extents": [{
            "start_bytes": 100 * MOD.GIB, "length_bytes": 80 * MOD.GIB,
        }],
    }
    return {
        "disk": disk, "firmware": firmware,
        "partition_map": partition_map, "install_mode": mode,
    }


class PartitionPlannerTests(unittest.TestCase):
    def test_bios_gpt_root_partition_stays_inside_free_extent(self):
        disk = {"eligible_for_manual_selection": True, "size_bytes": 64 * MOD.GIB,
                "device_path": "/dev/sdb", "identity_fingerprint": "a" * 64}
        partition_map = {"verified": True, "disk_identity_fingerprint": "a" * 64,
                         "table_type": "gpt", "partitions": [],
                         "verified_free_extents": [{"start_bytes": 1024 * 1024,
                                                    "length_bytes": 40 * MOD.GIB}]}
        result = MOD.plan_layout(disk=disk, firmware="bios-legacy",
                                 partition_map=partition_map,
                                 install_mode="verified-unallocated-space")
        free_end = 1024 * 1024 + 40 * MOD.GIB
        root = next(item for item in result["proposed_partitions"] if item["role"] == "alpha-root")
        self.assertEqual(root["start_bytes"] + root["size_bytes"], free_end)
        self.assertEqual(result["proposed_partitions"][0]["size_bytes"], MOD.BIOS_GRUB_SIZE)

    def test_uefi_preview_uses_verified_free_space_and_preserves_existing_os(self):
        data = fixture()
        result = MOD.plan_layout(**data)
        self.assertEqual(result["status"], "preview-requires-independent-destructive-confirmation")
        self.assertEqual(result["partition_table"], "gpt")
        self.assertEqual(result["proposed_partitions"][0]["role"], "efi-system-partition")
        self.assertEqual(result["proposed_partitions"][1]["role"], "alpha-root")
        self.assertTrue(result["preservation_policy"]["existing_partitions_deleted"] is False)
        self.assertFalse(result["safety"]["installation_authorized"])
        self.assertFalse(result["safety"]["disk_writes"])

    def test_bios_on_gpt_reserves_bios_boot_area(self):
        data = fixture(firmware="bios-legacy", mode="verified-unallocated-space")
        data["partition_map"]["partitions"] = []
        result = MOD.plan_layout(**data)
        self.assertEqual(result["boot_mode"], "bios-on-gpt")
        self.assertEqual(result["proposed_partitions"][0]["role"], "bios-boot")

    def test_rejects_free_extent_overlapping_existing_partition(self):
        data = fixture()
        data["partition_map"]["verified_free_extents"][0]["start_bytes"] = 80 * MOD.GIB
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_reuses_only_explicitly_verified_efi_partition(self):
        data = fixture()
        data["partition_map"]["partitions"].append({
            "role": "efi-system-partition", "verified": True, "reusable": True,
            "start_bytes": 0, "size_bytes": 512 * MOD.MIB,
        })
        result = MOD.plan_layout(**data)
        self.assertEqual([p["role"] for p in result["proposed_partitions"]], ["alpha-root"])

    def test_rejects_unverified_free_space(self):
        data = fixture()
        data["partition_map"]["verified"] = False
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_rejects_stale_disk_fingerprint(self):
        data = fixture()
        data["partition_map"]["disk_identity_fingerprint"] = "b" * 64
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_rejects_existing_os_mode_without_identified_os(self):
        data = fixture()
        data["partition_map"]["partitions"][0]["operating_system"] = "not-determined"
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_rejects_insufficient_contiguous_free_space(self):
        data = fixture()
        data["partition_map"]["verified_free_extents"][0]["length_bytes"] = 8 * MOD.GIB
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_rejects_overlapping_free_extents(self):
        data = fixture()
        data["partition_map"]["verified_free_extents"].append({
            "start_bytes": 110 * MOD.GIB, "length_bytes": 20 * MOD.GIB,
        })
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)

    def test_rejects_unknown_firmware_and_unsupported_install_mode(self):
        data = fixture()
        data["firmware"] = "unknown"
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)
        data = fixture()
        data["install_mode"] = "erase-entire-disk"
        with self.assertRaises(MOD.PartitionPlanError):
            MOD.plan_layout(**data)


if __name__ == "__main__":
    unittest.main()
