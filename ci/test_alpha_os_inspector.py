import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-os-inspector.py"
spec = importlib.util.spec_from_file_location("alpha_os_inspector", MODULE_PATH)
MOD = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MOD)


class ExistingOSInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.mountpoint = "/mnt/old-system"
        etc = self.root / "mnt/old-system/etc"
        etc.mkdir(parents=True)
        (etc / "os-release").write_text(
            'ID=debian\nPRETTY_NAME="Debian GNU/Linux 13"\nVERSION_ID="13"\n'
        )
        self.entries = [{
            "mountpoint": self.mountpoint,
            "major_minor": "8:17",
            "filesystem": "ext4",
            "source": "/dev/sdb1",
            "read_only": True,
        }]

    def tearDown(self):
        self.temp.cleanup()

    def test_identifies_linux_only_from_read_only_mounted_os_release(self):
        result = MOD.inspect_mount(
            self.mountpoint, confirm=True, entries=self.entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "identified-linux")
        self.assertEqual(result["operating_system"], "linux")
        self.assertEqual(result["distribution_id"], "debian")
        self.assertEqual(result["version_id"], "13")
        self.assertFalse(result["safety"]["block_devices_opened"])
        self.assertFalse(result["safety"]["file_execution"])
        self.assertFalse(result["safety"]["writes"])

    def test_requires_explicit_confirmation(self):
        result = MOD.inspect_mount(
            self.mountpoint, confirm=False, entries=self.entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "confirmation-required")

    def test_rejects_writable_mount(self):
        entries = [dict(self.entries[0], read_only=False)]
        result = MOD.inspect_mount(
            self.mountpoint, confirm=True, entries=entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "read-only-mount-required")

    def test_refuses_unmounted_path_without_attempting_mount(self):
        result = MOD.inspect_mount(
            "/mnt/not-mounted", confirm=True, entries=self.entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "not-mounted")
        self.assertFalse(result["safety"]["automount"])

    def test_refuses_symlink_mountpoint(self):
        (self.root / "mnt/link").symlink_to(self.root / "mnt/old-system")
        result = MOD.inspect_mount(
            "/mnt/link", confirm=True,
            entries=[dict(self.entries[0], mountpoint="/mnt/link")],
            root=str(self.root),
        )
        self.assertEqual(result["status"], "metadata-unavailable")
        self.assertIn("Too many levels of symbolic links", result["reason"])

    def test_refuses_symlink_os_release(self):
        etc = self.root / "mnt/old-system/etc"
        (etc / "os-release").unlink()
        (etc / "os-release").symlink_to("/etc/passwd")
        result = MOD.inspect_mount(
            self.mountpoint, confirm=True, entries=self.entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "metadata-unavailable")

    def test_does_not_identify_unknown_filesystem_as_an_os(self):
        etc = self.root / "mnt/old-system/etc"
        (etc / "os-release").unlink()
        (etc / "os-release").write_text("NAME=Unknown\n")
        result = MOD.inspect_mount(
            self.mountpoint, confirm=True, entries=self.entries, root=str(self.root)
        )
        self.assertEqual(result["status"], "unrecognized")
        self.assertEqual(result["operating_system"], "not-determined")


if __name__ == "__main__":
    unittest.main()
