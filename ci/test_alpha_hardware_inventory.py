import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-hardware-inventory.py"
SPEC = importlib.util.spec_from_file_location("alpha_hardware_inventory", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class HardwareInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        MOD.ROOT = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, value):
        target = MOD.ROOT / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value, encoding="utf-8")

    def test_cpu_and_memory_are_read_without_privileges(self):
        self.put("/proc/cpuinfo", "vendor_id : GenuineIntel\nmodel name : Intel Pentium Dual E2180\nflags : fpu lm sse2\n")
        self.put("/proc/meminfo", "MemTotal: 3072000 kB\nMemAvailable: 1024000 kB\nSwapTotal: 0 kB\n")
        cpu = MOD.cpu_inventory()
        mem = MOD.memory_inventory()
        self.assertEqual(cpu["model"], "Intel Pentium Dual E2180")
        self.assertTrue(cpu["supports_64bit_flag"])
        self.assertEqual(mem["total_bytes"], 3072000 * 1024)

    def test_bios_mode_is_not_misreported_as_uefi(self):
        self.assertEqual(MOD.firmware_inventory()["boot_mode"], "bios_or_csm")
        efi = MOD.ROOT / "sys/firmware/efi"
        efi.mkdir(parents=True)
        self.assertEqual(MOD.firmware_inventory()["boot_mode"], "uefi")

    def test_pci_classifies_display_and_network_devices(self):
        for address, cls in (("0000:00:02.0", "0x030000"), ("0000:00:19.0", "0x020000")):
            dev = MOD.ROOT / "sys/bus/pci/devices" / address
            dev.mkdir(parents=True)
            (dev / "class").write_text(cls, encoding="utf-8")
        devices = MOD.pci_inventory()
        self.assertEqual([d["type"] for d in devices], ["display", "network"])\n        self.assertEqual(devices[0]["driver_status"], "not_bound_or_unknown")

    def test_storage_excludes_pseudo_devices(self):
        base = MOD.ROOT / "sys/block"
        for name in ("sda", "loop0"):
            dev = base / name
            dev.mkdir(parents=True)
            (dev / "size").write_text("2048", encoding="utf-8")
        disks = MOD.storage_inventory()
        self.assertEqual([d["name"] for d in disks], ["sda"])
        self.assertEqual(disks[0]["size_bytes"], 2048 * 512)

    def test_network_excludes_loopback_and_marks_wireless(self):
        base = MOD.ROOT / "sys/class/net"
        (base / "lo").mkdir(parents=True)
        wlan = base / "wlan0"
        (wlan / "wireless").mkdir(parents=True)
        (wlan / "address").write_text("00:11:22:33:44:55", encoding="utf-8")
        (wlan / "operstate").write_text("up", encoding="utf-8")
        result = MOD.network_inventory()
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["wireless"])


if __name__ == "__main__":
    unittest.main()
