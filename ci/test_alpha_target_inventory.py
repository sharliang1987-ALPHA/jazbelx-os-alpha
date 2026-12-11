import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-target-inventory.py"
spec = importlib.util.spec_from_file_location("alpha_target_inventory", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


class TargetInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sys_block = self.root / "sys/class/block"
        self.sys_dev = self.root / "sys/dev/block"
        self.proc = self.root / "proc"
        self.sys_block.mkdir(parents=True)
        self.sys_dev.mkdir(parents=True)
        self.proc.mkdir()
        self.by_id = self.root / "dev/disk/by-id"
        self.by_id.mkdir(parents=True)
        self.devices = self.root / "sys/devices"
        self.devices.mkdir()
        self._disk("sda", "8:0", "USB Installer")
        self._partition("sda1", "8:1", "sda", "1")
        self._disk("sdb", "8:16", "Target SSD")
        self._partition("sdb1", "8:17", "sdb", "1")
        (self.proc / "cmdline").write_text("boot=live components quiet")
        (self.proc / "swaps").write_text("Filename Type Size Used Priority\n")
        (self.proc / "mountinfo").write_text(
            "25 1 8:1 / /run/live/medium rw - vfat /dev/sda1 rw\n"
        )
        MOD.SYS_BLOCK = self.sys_block
        MOD.SYS_DEV_BLOCK = self.sys_dev
        MOD.PROC_CMDLINE = self.proc / "cmdline"
        MOD.PROC_SWAPS = self.proc / "swaps"
        MOD.PROC_MOUNTINFO = self.proc / "mountinfo"
        MOD.DEV_DISK_BY_ID = self.by_id

    def tearDown(self):
        self.temp.cleanup()

    def _disk(self, name, dev, model):
        real = self.devices / name
        (real / "device").mkdir(parents=True)
        (real / "size").write_text("1000000")
        (real / "removable").write_text("1" if name == "sda" else "0")
        (real / "ro").write_text("0")
        (real / "device/model").write_text(model)
        (real / "device/vendor").write_text("TestVendor")
        (self.sys_block / name).symlink_to(real)
        (self.sys_dev / dev).symlink_to(real)
        if name == "sdb":
            (self.by_id / "ata-TEST_TARGET_SSD").symlink_to(real)

    def _partition(self, name, dev, parent, number):
        real = self.devices / parent / name
        real.mkdir(parents=True)
        (real / "partition").write_text(number)
        (real / "size").write_text("500000")
        (real / "dev").write_text(dev)
        (self.sys_block / name).symlink_to(real)
        (self.sys_dev / dev).symlink_to(real)

    def test_identifies_live_usb_and_leaves_separate_unmounted_disk_selectable(self):
        result = MOD.inventory()
        self.assertEqual(result["live_media"]["status"], "identified")
        disks = {item["name"]: item for item in result["disks"]}
        self.assertFalse(disks["sda"]["selectable"])
        self.assertTrue(disks["sdb"]["selectable"])
        self.assertFalse(disks["sdb"]["mounted"])

    def test_unknown_live_media_blocks_every_disk(self):
        (self.proc / "mountinfo").write_text("")
        result = MOD.inventory()
        self.assertEqual(result["live_media"]["status"], "unknown")
        self.assertTrue(all(not disk["selectable"] for disk in result["disks"]))

    def test_mounted_target_disk_is_blocked(self):
        (self.proc / "mountinfo").write_text(
            "25 1 8:1 / /run/live/medium rw - vfat /dev/sda1 rw\n"
            "26 1 8:17 / /mnt/data rw - ext4 /dev/sdb1 rw\n"
        )
        result = MOD.inventory()
        disks = {item["name"]: item for item in result["disks"]}
        self.assertFalse(disks["sdb"]["selectable"])
        self.assertIn("Contiene un sistema de archivos montado.", disks["sdb"]["blocked_reasons"])


    def test_target_requires_persistent_by_id_identity(self):
        (self.by_id / "ata-TEST_TARGET_SSD").unlink()
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        self.assertFalse(target["selectable"])
        self.assertEqual(target["stable_ids"], [])
        self.assertEqual(target["identity_confidence"], "unstable-kernel-device-name")

    def test_disk_with_sysfs_holder_is_blocked_as_composite_storage(self):
        holder = self.sys_block / "sdb" / "holders" / "dm-0"
        holder.parent.mkdir()
        holder.symlink_to(self.devices / "sda")
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        self.assertFalse(target["selectable"])
        self.assertTrue(any("volumen compuesto" in reason for reason in target["blocked_reasons"]))

    def test_inventory_exposes_stable_id_and_topology(self):
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        self.assertEqual(target["stable_ids"], ["ata-TEST_TARGET_SSD"])
        self.assertEqual(target["identity_confidence"], "persistent-by-id")
        self.assertEqual(target["topology"]["holders"], [])

    def test_inventory_lists_partitions_without_guessing_filesystem_or_os(self):
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        self.assertEqual(len(target["partitions"]), 1)
        partition = target["partitions"][0]
        self.assertEqual(partition["device_path"], "/dev/sdb1")
        self.assertEqual(partition["filesystem"], "not-inspected-read-only-policy")
        self.assertEqual(partition["operating_system"], "not-determined")
        self.assertFalse(partition["mounted"])
    def test_mounted_partition_is_reported_and_protects_parent_disk(self):
        (self.proc / "mountinfo").write_text(
            "25 1 8:1 / /run/live/medium rw - vfat /dev/sda1 rw\\n"
            "26 1 8:17 / /mnt/target rw - ext4 /dev/sdb1 rw\\n"
        )
        result = MOD.inventory()
        disks = {item["name"]: item for item in result["disks"]}
        target = disks["sdb"]
        self.assertFalse(target["selectable"])
        partition = target["partitions"][0]
        self.assertTrue(partition["mounted"])
        self.assertEqual(partition["filesystem"], "not-inspected-read-only-policy")
        self.assertIn("Partición montada; no utilizable como destino.", partition["blocked_reasons"])

    def test_partition_mount_metadata_comes_only_from_mountinfo(self):
        (self.proc / "mountinfo").write_text(
            "25 1 8:1 / /run/live/medium rw - vfat /dev/sda1 rw\\n"
            "26 1 8:17 / /mnt/existing ro - ext4 /dev/sdb1 ro\\n"
        )
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        partition = target["partitions"][0]
        self.assertEqual(partition["filesystem"], "mountinfo-only")
        self.assertEqual(partition["mounts"], [{
            "mountpoint": "/mnt/existing",
            "filesystem": "ext4",
            "read_only": True,
            "source": "/dev/sdb1",
            "mount_role": "manually-mounted-volume",
            "role_confidence": "low",
            "operating_system": "not-determined",
        }])
        self.assertEqual(partition["operating_system"], "not-determined")

    def test_swap_partition_is_reported_and_protects_parent_disk(self):
        (self.proc / "swaps").write_text(
            "Filename Type Size Used Priority\\n/dev/sdb1 partition 1024 0 -2\\n"
        )
        result = MOD.inventory()
        target = next(item for item in result["disks"] if item["name"] == "sdb")
        self.assertFalse(target["selectable"])
        self.assertTrue(target["partitions"][0]["swap_active"])
        self.assertIn("Partición usada como swap.", target["partitions"][0]["blocked_reasons"])

    def test_mount_role_classification_never_claims_an_operating_system(self):
        cases = [
            ("/run/live/medium", "vfat", "live-installation-media", "high"),
            ("/boot/efi", "vfat", "efi-system-partition-mount", "medium"),
            ("/boot", "ext4", "boot-partition-mount", "medium"),
            ("/", "ext4", "root-filesystem-mount", "medium"),
            ("/mnt/archive", "ntfs", "manually-mounted-volume", "low"),
            ("/unknown", "ext4", "other-mounted-filesystem", "low"),
        ]
        for mountpoint, filesystem, expected_role, expected_confidence in cases:
            with self.subTest(mountpoint=mountpoint):
                role, confidence = MOD.classify_mount_role(mountpoint, filesystem)
                self.assertEqual(role, expected_role)
                self.assertEqual(confidence, expected_confidence)
        self.assertEqual("not-determined", MOD.mount_devices()[2][0]["operating_system"])

    def test_never_claims_disk_writes_or_automatic_selection(self):
        result = MOD.inventory()
        self.assertTrue(result["safety"]["read_only"])
        self.assertFalse(result["safety"]["block_devices_opened"])
        self.assertFalse(result["safety"]["disk_writes"])
        self.assertFalse(result["safety"]["automatic_selection"])


if __name__ == "__main__":
    unittest.main()
