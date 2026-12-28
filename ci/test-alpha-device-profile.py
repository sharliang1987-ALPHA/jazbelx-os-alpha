#!/usr/bin/env python3
"""Deterministic fixture tests for the ALPHA device capability collector."""
import importlib.util
import tempfile
import unittest
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/device_profile.py"
sys.path.insert(0, str(SOURCE.parent))
spec = importlib.util.spec_from_file_location("alpha_device_profile", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DeviceProfileTests(unittest.TestCase):
    def make_roots(self, chassis=None, touch=False, battery=False):
        temp = tempfile.TemporaryDirectory()
        base = Path(temp.name)
        proc, sysfs = base / "proc", base / "sys"
        (proc / "bus/input").mkdir(parents=True)
        (sysfs / "class/dmi/id").mkdir(parents=True)
        (sysfs / "class/input").mkdir(parents=True)
        (sysfs / "class/power_supply").mkdir(parents=True)
        (sysfs / "class/drm").mkdir(parents=True)
        (sysfs / "class/block").mkdir(parents=True)
        (sysfs / "class/net").mkdir(parents=True)
        (proc / "meminfo").write_text("MemTotal: 4096000 kB\nMemAvailable: 2048000 kB\n")
        if chassis is not None:
            (sysfs / "class/dmi/id/chassis_type").write_text(str(chassis))
        if touch:
            (proc / "bus/input/devices").write_text('N: Name="Generic Touchscreen"\n')
        if battery:
            b = sysfs / "class/power_supply/BAT0"
            b.mkdir()
            (b / "type").write_text("Battery")
            (b / "status").write_text("Discharging")
            (b / "capacity").write_text("73")
        return temp, proc, sysfs

    def test_desktop_from_smbios(self):
        temp, proc, sysfs = self.make_roots(chassis=3)
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        self.assertEqual(profile["device_class"], "desktop")
        self.assertEqual(profile["compute"]["memory"]["total_bytes"], 4096000 * 1024)

    def test_tablet_from_smbios_and_touch(self):
        temp, proc, sysfs = self.make_roots(chassis=30, touch=True)
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        self.assertEqual(profile["device_class"], "tablet")
        self.assertTrue(profile["input"]["touch"])

    def test_unknown_hardware_is_nonfatal(self):
        temp, proc, sysfs = self.make_roots()
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        self.assertEqual(profile["device_class"], "unknown")
        self.assertIsNone(profile["sensors"]["camera"])

    def test_laptop_inferred_from_battery(self):
        temp, proc, sysfs = self.make_roots(battery=True)
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        self.assertEqual(profile["device_class"], "laptop")
        self.assertEqual(profile["power"]["percent"], 73)

    def test_rotational_disk_selects_lite_profile(self):
        temp, proc, sysfs = self.make_roots(chassis=3)
        disk = sysfs / "class/block/sda"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue/rotational").write_text("1")
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        self.assertEqual(profile["storage"]["rotational_devices"], 1)
        self.assertEqual(profile["performance_profile"], "lite")

    def test_profile_does_not_expose_device_identifiers(self):
        temp, proc, sysfs = self.make_roots(chassis=3)
        with temp:
            profile = module.collect_profile(proc_root=proc, sys_root=sysfs)
        encoded = str(profile).lower()
        self.assertNotIn("serial", encoded)
        self.assertNotIn("mac_address", encoded)
        self.assertNotIn("imei", encoded)


if __name__ == "__main__":
    unittest.main(verbosity=2)
