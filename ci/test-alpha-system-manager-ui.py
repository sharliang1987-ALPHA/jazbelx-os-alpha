import ast, re, unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager_ui.py"
AUTOSTART = ROOT / "alpha-layer/config/includes.chroot/etc/xdg/openbox/autostart"
PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot"
INSTALLER_PACKAGES = ROOT / "alpha-layer/config/package-lists/alpha-installer.list.chroot"


class SystemManagerUITests(unittest.TestCase):
    def test_bootloader_package_names_are_valid(self):
        for package_file in (PACKAGES, INSTALLER_PACKAGES):
            packages = package_file.read_text(encoding="utf-8").split()
            self.assertIn("grub-pc-bin", packages)
            self.assertIn("grub-efi-amd64-bin", packages)
            self.assertNotIn("ngrub-pc-bin", packages)
            self.assertNotIn("ngrub-efi-amd64-bin", packages)

    def test_ui_uses_fixed_pkexec_command_and_no_shell(self):
        source = SOURCE.read_text(encoding="utf-8")
        ast.parse(source)
        self.assertIn('"pkexec"', source)
        self.assertIn('"apply"', source)
        self.assertIn("self.fingerprint", source)
        self.assertNotIn("shell=True", source)
        self.assertIn("REPORT.read_text", source)
        self.assertIn("messagebox.askyesno", source)

    def test_polkit_client_and_openbox_agent_are_packaged_and_started(self):
        packages = PACKAGES.read_text(encoding="utf-8")
        autostart = AUTOSTART.read_text(encoding="utf-8")

        self.assertRegex(packages, r"(?m)^pkexec$")
        self.assertRegex(packages, r"(?m)^lxpolkit$")

        # Keep the session helper independent from Guardian: Guardian owns only
        # PCManFM, Tint2 and Assistant. Require lxpolkit to be launched in the
        # background, while allowing stdout/stderr to be captured in its log.
        self.assertRegex(
            autostart,
            r"(?m)^if command -v lxpolkit >/dev/null 2>&1; then "
            r"lxpolkit.*& fi$",
        )
        self.assertIn("/tmp/alpha-lxpolkit.log", autostart)


if __name__ == "__main__":
    unittest.main()
