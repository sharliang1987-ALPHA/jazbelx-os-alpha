import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-partition-table-reader.py"
spec = importlib.util.spec_from_file_location("alpha_partition_table_reader", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


def gpt_document():
    return {"partitiontable": {
        "label": "gpt", "sectorsize": 512, "sectors": 1000000,
        "firstlba": 34, "lastlba": 999966,
        "partitions": [
            {"node": "/dev/sdb1", "start": 2048, "size": 102400, "type": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "name": "EFI"},
            {"node": "/dev/sdb2", "start": 104448, "size": 200000, "type": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", "name": "Windows"},
        ],
    }}


class PartitionTableReaderTests(unittest.TestCase):
    def test_parses_gpt_and_calculates_only_verified_free_extents(self):
        result = MOD.parse_sfdisk_document(
            gpt_document(), device_path="/dev/sdb",
            identity_fingerprint="a" * 64, disk_size_bytes=512000000,
        )
        self.assertEqual(result["table_type"], "gpt")
        self.assertEqual(result["partitions"][0]["role"], "efi-system-partition")
        self.assertEqual(result["partitions"][1]["role"], "microsoft-basic-data")
        self.assertTrue(result["verified"])
        self.assertTrue(result["safety"]["disk_writes"] is False)
        self.assertTrue(result["verified_free_extents"])

    def test_rejects_gpt_without_explicit_usable_lba_boundaries(self):
        document = gpt_document()
        del document["partitiontable"]["firstlba"]
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_rejects_overlapping_partitions(self):
        document = gpt_document()
        document["partitiontable"]["partitions"][1]["start"] = 50000
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_rejects_partition_outside_disk(self):
        document = gpt_document()
        document["partitiontable"]["partitions"][0]["start"] = 999900
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_rejects_unknown_table_type(self):
        document = gpt_document()
        document["partitiontable"]["label"] = "bsd"
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_rejects_partition_path_from_another_disk(self):
        document = gpt_document()
        document["partitiontable"]["partitions"][0]["node"] = "/dev/sdc1"
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_rejects_partition_node_with_similar_but_not_exact_disk_prefix(self):
        document = gpt_document()
        document["partitiontable"]["partitions"][0]["node"] = "/dev/sdb1evil"
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=512000000)

    def test_accepts_nvme_partition_suffix_only_with_p_separator(self):
        document = gpt_document()
        document["partitiontable"]["partitions"][0]["node"] = "/dev/nvme0n1p1"
        result = MOD.parse_sfdisk_document(document, device_path="/dev/nvme0n1",
                                           identity_fingerprint="a" * 64, disk_size_bytes=512000000)
        self.assertEqual(result["partitions"][0]["device_path"], "/dev/nvme0n1p1")

    def test_rejects_mbr_extended_partition_until_logical_layout_is_supported(self):
        document = {"partitiontable": {
            "label": "dos", "sectorsize": 512, "sectors": 100000,
            "partitions": [{"node": "/dev/sdb1", "start": 2048, "size": 50000, "type": "0f"}],
        }}
        with self.assertRaises(MOD.PartitionTableError):
            MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                      identity_fingerprint="a" * 64, disk_size_bytes=51200000)

    def test_accepts_basic_mbr_primary_partition(self):
        document = {"partitiontable": {
            "label": "dos", "sectorsize": 512, "sectors": 100000,
            "partitions": [{"node": "/dev/sdb1", "start": 2048, "size": 50000, "type": "83"}],
        }}
        result = MOD.parse_sfdisk_document(document, device_path="/dev/sdb",
                                           identity_fingerprint="a" * 64, disk_size_bytes=51200000)
        self.assertEqual(result["table_type"], "mbr")

    def test_device_confirmation_and_inventory_are_mandatory(self):
        with self.assertRaises(MOD.PartitionTableError):
            MOD.read_partition_table(
                device_path="/dev/sdb", identity_fingerprint="a" * 64,
                disk_size_bytes=512000000, confirmed_device_path="/dev/sdc",
                inventory={},
            )

    def test_rejects_unselectable_or_mounted_device_before_sfdisk(self):
        inventory = {"phase": "installer-target-inventory", "disks": [{
            "device_path": "/dev/sdb", "selectable": False, "mounted": True,
            "swap_active": False, "read_only": False, "size_bytes": 512000000,
            "stable_ids": ["wwn-TEST"],
        }]}
        with self.assertRaises(MOD.PartitionTableError):
            MOD.read_partition_table(
                device_path="/dev/sdb", identity_fingerprint="a" * 64,
                disk_size_bytes=512000000, confirmed_device_path="/dev/sdb",
                inventory=inventory,
            )


if __name__ == "__main__":
    unittest.main()
